from base64 import b64encode
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from app import create_app
import config
from database import Database
from detector import VehicleDetector
from parking_manager import ParkingManager


SLOTS = [
    {"slot_id": "A1", "polygon": [[0.08, 0.56], [0.27, 0.56], [0.27, 0.91], [0.08, 0.91]]},
    {"slot_id": "A2", "polygon": [[0.29, 0.56], [0.48, 0.56], [0.48, 0.91], [0.29, 0.91]]},
]


class FakeDetector:
    def __init__(self, detections=None):
        self.detections = detections or []

    def detect(self, _frame):
        return list(self.detections)


class ParkingSystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = Database(self.root / "parking.db", SLOTS)
        self.detector = FakeDetector()
        self.app = create_app(self.database, self.detector, self.root / "videos")
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def test_dashboard_and_api_routes(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        js_response = self.client.get("/static/js/dashboard.js")
        css_response = self.client.get("/static/css/style.css")
        self.assertEqual(js_response.status_code, 200)
        self.assertEqual(css_response.status_code, 200)
        js_response.close()
        css_response.close()
        self.assertEqual(self.client.get("/api/health").json["status"], "ok")
        dashboard = self.client.get("/api/dashboard").json
        self.assertEqual(dashboard["total_spaces"], 2)
        self.assertEqual(dashboard["available_spaces"], 2)
        self.assertEqual(len(self.client.get("/api/slots").json["slots"]), 2)
        self.assertEqual(self.client.get("/api/records/nope").status_code, 400)

    def test_shared_password_protects_app_routes_but_allows_health_check(self):
        with patch.object(config, "REQUIRE_AUTH", True), patch.object(
            config, "DEMO_PASSWORD", "test-demo-password"
        ):
            protected_app = create_app(
                self.database, self.detector, self.root / "protected-videos"
            )
        client = protected_app.test_client()

        self.assertEqual(client.get("/").status_code, 401)
        self.assertEqual(client.get("/api/dashboard").status_code, 401)
        self.assertEqual(client.get("/api/health").status_code, 200)

        credentials = b64encode(b"demo:test-demo-password").decode("ascii")
        response = client.get("/", headers={"Authorization": f"Basic {credentials}"})
        self.assertEqual(response.status_code, 200)

    def test_shared_password_protection_fails_closed_without_a_password(self):
        with patch.object(config, "REQUIRE_AUTH", True), patch.object(
            config, "DEMO_PASSWORD", None
        ):
            with self.assertRaisesRegex(RuntimeError, "PARKING_DEMO_PASSWORD"):
                create_app(self.database, self.detector, self.root / "protected-videos")

    def test_default_configuration_has_at_least_ten_valid_slots(self):
        slots = config.load_slots()
        self.assertGreaterEqual(len(slots), 10)
        self.assertEqual(len({slot["slot_id"] for slot in slots}), len(slots))

    def test_vehicle_detector_filters_and_formats_yolo_output(self):
        class Number:
            def __init__(self, value):
                self.value = value

            def item(self):
                return self.value

            def tolist(self):
                return self.value

        class Box:
            def __init__(self, class_id, bbox, confidence):
                self.cls = [Number(class_id)]
                self.xyxy = [Number(bbox)]
                self.conf = [Number(confidence)]

        class Model:
            def predict(self, **_kwargs):
                return [type("Result", (), {
                    "names": {2: "car", 0: "person"},
                    "boxes": [Box(2, [10.2, 20.4, 90.1, 80.8], 0.91), Box(0, [1, 2, 3, 4], 0.8)],
                })()]

        detector = VehicleDetector()
        detector._model = Model()
        detections = detector.detect(np.zeros((100, 100, 3), dtype=np.uint8))
        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0]["class"], "car")
        self.assertEqual(detections[0]["bbox"], [10, 20, 90, 81])

    def test_slot_occupancy_debounces_and_logs_one_entry_then_exit(self):
        manager = ParkingManager(self.database, self.detector, settle_frames=3)
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        car = {"class": "car", "confidence": 0.9, "bbox": [100, 220, 200, 280]}
        manager.handle_frame(frame, [car])
        manager.handle_frame(frame, [car])
        self.assertEqual(self.database.dashboard_stats()["occupied_spaces"], 0)
        manager.handle_frame(frame, [car])
        self.assertEqual(self.database.dashboard_stats()["occupied_spaces"], 1)
        manager.handle_frame(frame, [car])
        manager.handle_frame(frame, [car])
        manager.handle_frame(frame, [car])
        self.assertEqual(len(self.database.recent_events(20, "entry")), 1)
        second_car = {"class": "car", "confidence": 0.88, "bbox": [220, 220, 280, 280]}
        for _ in range(3):
            manager.handle_frame(frame, [car, second_car])
        self.assertTrue(self.database.dashboard_stats()["is_full"])
        self.assertTrue(
            any(
                "capacity reached" in row["message"].lower()
                for row in self.database.recent_events(20)
            )
        )
        self.assertEqual(len(self.database.recent_events(20, "entry")), 2)
        for _ in range(3):
            manager.handle_frame(frame, [])
        self.assertEqual(self.database.dashboard_stats()["available_spaces"], 2)
        self.assertEqual(len(self.database.recent_events(20, "exit")), 2)
        reopened = Database(self.root / "parking.db", SLOTS)
        self.assertEqual(len(reopened.recent_events(20, "entry")), 2)
        self.assertEqual(len(reopened.recent_events(20, "exit")), 2)

    def test_video_processing_runs_through_opencv_frames(self):
        video_path = self.root / "short.avi"
        writer = cv2.VideoWriter(
            str(video_path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (640, 360)
        )
        self.assertTrue(writer.isOpened(), "OpenCV test video writer did not open")
        for _ in range(4):
            writer.write(np.zeros((360, 640, 3), dtype=np.uint8))
        writer.release()

        self.detector.detections = [
            {"class": "car", "confidence": 0.9, "bbox": [100, 220, 200, 280]}
        ]
        manager = self.app.extensions["parking_manager"]
        manager.start(video_path)
        deadline = time.time() + 8
        while manager.status()["state"] == "running" and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(manager.status()["state"], "completed")
        self.assertGreater(manager.status()["frame_number"], 0)
        self.assertIsNotNone(manager.frame_jpeg())
        self.assertEqual(self.database.dashboard_stats()["occupied_spaces"], 1)

    def test_bundled_sample_mp4_is_readable(self):
        sample_path = Path(__file__).resolve().parents[1] / "videos" / "sample_parking.mp4"
        capture = cv2.VideoCapture(str(sample_path))
        try:
            self.assertTrue(capture.isOpened(), "Bundled sample MP4 could not be opened")
            self.assertGreater(capture.get(cv2.CAP_PROP_FRAME_COUNT), 0)
            ok, frame = capture.read()
            self.assertTrue(ok)
            self.assertEqual(frame.shape[:2], (360, 640))
        finally:
            capture.release()

    def test_upload_rejects_bad_extension_and_missing_video_start(self):
        bad_upload = self.client.post(
            "/api/video/upload",
            data={"video": (io_bytes(b"not a video"), "notes.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_upload.status_code, 400)
        start = self.client.post("/api/video/start", json={})
        self.assertEqual(start.status_code, 400)

    def test_video_upload_api_starts_processing(self):
        source = self.root / "upload.avi"
        writer = cv2.VideoWriter(
            str(source), cv2.VideoWriter_fourcc(*"MJPG"), 10, (640, 360)
        )
        self.assertTrue(writer.isOpened())
        writer.write(np.zeros((360, 640, 3), dtype=np.uint8))
        writer.release()

        with source.open("rb") as video_file:
            response = self.client.post(
                "/api/video/upload",
                data={"video": (video_file, "demo.avi")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 201, response.json)
        started = self.client.post(
            "/api/video/start", json={"filename": response.json["filename"]}
        )
        self.assertEqual(started.status_code, 202, started.json)
        manager = self.app.extensions["parking_manager"]
        deadline = time.time() + 8
        while manager.status()["state"] == "running" and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(manager.status()["state"], "completed")

    def test_booking_reserves_slot_checks_out_and_exports_csv(self):
        response = self.client.post(
            "/api/bookings",
            json={
                "slot_id": "A1",
                "vehicle_number": "mh 02 ab 1234",
                "driver_name": "Test Driver",
                "phone": "+91 98765 43210",
                "vehicle_type": "car",
            },
        )
        self.assertEqual(response.status_code, 201, response.json)
        booking = response.json["booking"]
        self.assertTrue(booking["booking_id"].startswith("PK-"))
        self.assertEqual(booking["vehicle_number"], "MH 02 AB 1234")
        slot = next(slot for slot in self.database.slots_status() if slot["slot_id"] == "A1")
        self.assertEqual(slot["status"], "reserved")
        self.assertEqual(self.database.dashboard_stats()["reserved_spaces"], 1)

        duplicate = self.client.post(
            "/api/bookings",
            json={
                "slot_id": "A1",
                "vehicle_number": "XX 00 YY 0000",
                "driver_name": "Another Driver",
                "phone": "9876543210",
                "vehicle_type": "car",
            },
        )
        self.assertEqual(duplicate.status_code, 409)
        manager = self.app.extensions["parking_manager"]
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        car = {"class": "car", "confidence": 0.9, "bbox": [100, 220, 200, 280]}
        for _ in range(manager.settle_frames):
            manager.handle_frame(frame, [car])
        self.assertEqual(
            next(slot for slot in self.database.slots_status() if slot["slot_id"] == "A1")["status"],
            "occupied",
        )

        checked_out = self.client.post(
            f"/api/bookings/{booking['booking_id']}/checkout"
        )
        self.assertEqual(checked_out.status_code, 200, checked_out.json)
        self.assertEqual(checked_out.json["booking"]["amount"], 30)
        self.assertEqual(self.database.dashboard_stats()["available_spaces"], 2)
        slot = next(slot for slot in self.database.slots_status() if slot["slot_id"] == "A1")
        self.assertEqual(slot["status"], "available")
        for _ in range(manager.settle_frames):
            manager.handle_frame(frame, [car])
        slot = next(slot for slot in self.database.slots_status() if slot["slot_id"] == "A1")
        self.assertEqual(slot["status"], "occupied")
        for _ in range(manager.settle_frames):
            manager.handle_frame(frame, [])
        self.assertEqual(self.database.dashboard_stats()["available_spaces"], 2)
        self.assertFalse(self.database.active_bookings())

        export = self.client.get("/api/logs.csv")
        self.assertEqual(export.status_code, 200)
        self.assertIn("text/csv", export.content_type)
        self.assertIn(b"MH 02 AB 1234", export.data)
        self.assertIn(b"entry", export.data)
        self.assertIn(b"exit", export.data)

    def test_checkout_rounds_partial_hour_up_to_next_hour(self):
        booking_response = self.client.post(
            "/api/bookings",
            json={
                "slot_id": "A1",
                "vehicle_number": "MH 01 AA 0001",
                "driver_name": "Test Driver",
                "phone": "9876543210",
                "vehicle_type": "motorcycle",
            },
        )
        booking_id = booking_response.json["booking"]["booking_id"]
        old_entry_time = (datetime.now(timezone.utc) - timedelta(minutes=61)).isoformat(
            timespec="seconds"
        )
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE bookings SET entry_time = ? WHERE booking_id = ?",
                (old_entry_time, booking_id),
            )
        checked_out = self.client.post(f"/api/bookings/{booking_id}/checkout")
        self.assertEqual(checked_out.status_code, 200, checked_out.json)
        self.assertEqual(checked_out.json["booking"]["hours"], 2)
        self.assertEqual(checked_out.json["booking"]["amount"], 60)

    def test_sample_discovery_lists_mp4_files_and_ignores_other_formats(self):
        self.app.config["VIDEO_DIR"] = self.root / "videos"
        video_dir = self.root / "videos"
        video_dir.mkdir(exist_ok=True)
        (video_dir / "parking_demo.MP4").write_bytes(b"sample")
        (video_dir / "parking_demo.avi").write_bytes(b"not an mp4")

        samples = self.client.get("/api/video/samples").json
        self.assertEqual(samples["videos"], ["parking_demo.MP4"])
        self.assertEqual(samples["default_video"], "parking_demo.MP4")
        self.assertEqual(
            self.client.get("/api/dashboard").json["default_video"],
            "parking_demo.MP4",
        )


def io_bytes(value):
    from io import BytesIO

    return BytesIO(value)


if __name__ == "__main__":
    unittest.main()
