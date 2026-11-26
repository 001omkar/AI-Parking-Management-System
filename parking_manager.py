"""Video processing, slot matching, and occupancy stabilization."""

import threading
import time
from pathlib import Path

import cv2
import numpy as np


class ParkingManager:
    def __init__(self, database, detector, settle_frames=3):
        self.database = database
        self.detector = detector
        self.settle_frames = settle_frames
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._worker = None
        self._stop_requested = False
        self._paused = False
        self._state = "stopped"
        self._error = None
        self._source_name = None
        self._frame_jpeg = None
        self._frame_number = 0
        self._latest_detections = []
        self._votes = {
            slot["slot_id"]: [bool(slot["occupied"]), bool(slot["occupied"]), 0]
            for slot in self.database.slots_status()
        }
        self._last_full_state = self.database.dashboard_stats()["is_full"]

    def status(self):
        with self._lock:
            return {
                "state": self._state,
                "source": self._source_name,
                "error": self._error,
                "frame_number": self._frame_number,
                "vehicle_count": len(self._latest_detections),
            }

    def latest_detections(self):
        with self._lock:
            return [dict(detection) for detection in self._latest_detections]

    def start(self, video_path):
        path = Path(video_path)
        if not path.is_file():
            raise ValueError(f"Video file does not exist: {path.name}")
        if path.suffix.lower() not in {".mp4", ".avi", ".mov", ".mkv"}:
            raise ValueError("Unsupported video format. Use MP4, AVI, MOV, or MKV.")
        with self._lock:
            if self._state in {"running", "paused"}:
                raise ValueError("Video processing is already active.")
            if self._worker is not None and self._worker.is_alive():
                raise ValueError("The previous video is still stopping; try again shortly.")
            self._stop_requested = False
            self._paused = False
            self._error = None
            self._source_name = path.name
            self._frame_number = 0
            self._state = "running"
            self._worker = threading.Thread(
                target=self._process_video, args=(path,), name="parking-video-worker", daemon=True
            )
            self._worker.start()
        self.database.log_activity("video", f"Started processing {path.name}.")

    def pause(self):
        with self._condition:
            if self._state != "running":
                raise ValueError("Video processing is not running.")
            self._paused = True
            self._state = "paused"
        self.database.log_activity("video", "Video processing paused.")

    def resume(self):
        with self._condition:
            if self._state != "paused":
                raise ValueError("Video processing is not paused.")
            self._paused = False
            self._state = "running"
            self._condition.notify_all()
        self.database.log_activity("video", "Video processing resumed.")

    def stop(self):
        with self._condition:
            if self._state not in {"running", "paused"}:
                raise ValueError("Video processing is not active.")
            self._stop_requested = True
            self._paused = False
            self._condition.notify_all()
        self.database.log_activity("video", "Video processing stop requested.")

    def handle_frame(self, frame, detections=None):
        detections = self.detector.detect(frame) if detections is None else detections
        height, width = frame.shape[:2]
        slots = self.database.slots_status()
        occupied_classes = {slot["slot_id"]: "vehicle" for slot in slots}
        occupied_now = set()
        for detection in detections:
            x1, y1, x2, y2 = detection["bbox"]
            center = ((x1 + x2) // 2, (y1 + y2) // 2)
            for slot in slots:
                polygon = np.asarray(
                    [
                        [round(point[0] * width), round(point[1] * height)]
                        for point in slot["polygon"]
                    ],
                    dtype=np.int32,
                )
                if cv2.pointPolygonTest(polygon, center, False) >= 0:
                    occupied_now.add(slot["slot_id"])
                    occupied_classes[slot["slot_id"]] = detection["class"]
                    break

        for slot in slots:
            slot_id = slot["slot_id"]
            candidate = slot_id in occupied_now
            committed, pending, count = self._votes.get(
                slot_id, (bool(slot["occupied"]), bool(slot["occupied"]), 0)
            )
            if bool(slot["occupied"]) != committed:
                committed = bool(slot["occupied"])
                pending = committed
                count = 0
            count = count + 1 if candidate == pending else 1
            pending = candidate
            if count >= self.settle_frames and committed != candidate:
                changed = self.database.set_slot_status(
                    slot_id, candidate, occupied_classes[slot_id]
                )
                committed = candidate
                if changed:
                    stats = self.database.dashboard_stats()
                    if stats["is_full"] != self._last_full_state:
                        if stats["is_full"]:
                            self.database.log_activity("alert", "Parking capacity reached: all slots are occupied.")
                        else:
                            self.database.log_activity("alert", "Parking capacity is available again.")
                        self._last_full_state = stats["is_full"]
            self._votes[slot_id] = [committed, pending, count]

        annotated = frame.copy()
        for detection in detections:
            x1, y1, x2, y2 = detection["bbox"]
            label = f"{detection['class']} {detection['confidence']:.0%}"
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (36, 190, 110), 2)
            cv2.putText(
                annotated,
                label,
                (x1, max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (36, 190, 110),
                2,
            )
        fresh_slots = self.database.slots_status()
        for slot in fresh_slots:
            polygon = np.asarray(
                [
                    [round(point[0] * width), round(point[1] * height)]
                    for point in slot["polygon"]
                ],
                dtype=np.int32,
            )
            color = (42, 75, 235) if slot["occupied"] else (36, 190, 110)
            cv2.polylines(annotated, [polygon], True, color, 2)
            cv2.putText(
                annotated,
                slot["slot_id"],
                tuple(polygon[0]),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                color,
                1,
            )
        with self._lock:
            self._latest_detections = [dict(detection) for detection in detections]
        return annotated

    def _process_video(self, path):
        capture = cv2.VideoCapture(str(path))
        try:
            if not capture.isOpened():
                raise ValueError("OpenCV could not open this video. Check that the file is a valid video.")
            fps = capture.get(cv2.CAP_PROP_FPS)
            frame_delay = 1.0 / fps if fps and 1 <= fps <= 120 else 1.0 / 25
            self.database.log_activity("video", f"Opened video source {path.name}.")
            while True:
                with self._condition:
                    while self._paused and not self._stop_requested:
                        self._condition.wait(timeout=0.5)
                    if self._stop_requested:
                        break
                ok, frame = capture.read()
                if not ok:
                    break
                annotated = self.handle_frame(frame)
                if self._frame_number % 10 == 0:
                    self.database.add_detections(self.latest_detections())
                ok, encoded = cv2.imencode(".jpg", annotated)
                if ok:
                    with self._lock:
                        self._frame_jpeg = encoded.tobytes()
                with self._lock:
                    self._frame_number += 1
                time.sleep(min(frame_delay, 0.1))
            self.database.log_activity(
                "video", "Video processing stopped." if self._stop_requested else "Video processing completed."
            )
        except Exception as error:
            with self._lock:
                self._state = "error"
                self._error = str(error)
            self.database.log_activity("error", f"Video processing failed: {error}")
        finally:
            capture.release()
            with self._lock:
                if self._state != "error":
                    self._state = "stopped" if self._stop_requested else "completed"

    def frame_jpeg(self):
        with self._lock:
            return self._frame_jpeg


def placeholder_frame():
    frame = np.zeros((480, 854, 3), dtype=np.uint8)
    for y in range(frame.shape[0]):
        shade = 18 + int(12 * y / frame.shape[0])
        frame[y, :] = (shade, shade - 2, shade - 5)
    for x in range(24, frame.shape[1], 48):
        cv2.line(frame, (x, 0), (x, frame.shape[0]), (28, 38, 48), 1)
    for y in range(24, frame.shape[0], 48):
        cv2.line(frame, (0, y), (frame.shape[1], y), (28, 38, 48), 1)
    center = (frame.shape[1] // 2, frame.shape[0] // 2 - 18)
    cv2.circle(frame, center, 39, (48, 62, 76), 1, cv2.LINE_AA)
    cv2.circle(frame, center, 4, (70, 190, 130), 1, cv2.LINE_AA)
    cv2.line(frame, (center[0] - 53, center[1]), (center[0] - 26, center[1]), (48, 62, 76), 1)
    cv2.line(frame, (center[0] + 26, center[1]), (center[0] + 53, center[1]), (48, 62, 76), 1)
    cv2.putText(
        frame,
        "CAMERA STANDBY",
        (frame.shape[1] // 2 - 118, center[1] + 74),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.75,
        (198, 211, 221),
        2,
    )
    cv2.putText(
        frame,
        "LOAD SAMPLE VIDEO OR UPLOAD FOOTAGE",
        (frame.shape[1] // 2 - 166, center[1] + 99),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (121, 145, 161),
        1,
    )
    return cv2.imencode(".jpg", frame)[1].tobytes()
