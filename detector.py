"""Lazy YOLOv8 vehicle detector."""

import threading
from typing import Any, cast


VEHICLE_CLASSES = {"car", "bus", "truck", "motorcycle"}


class VehicleDetector:
    def __init__(self, model_name="yolov8n.pt", confidence=0.35):
        self.model_name = model_name
        self.confidence = confidence
        self._model = None
        self._lock = threading.Lock()

    def _load_model(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                try:
                    from ultralytics import YOLO
                except ImportError as error:
                    raise RuntimeError(
                        "Ultralytics is not installed. Run: python -m pip install -r requirements.txt"
                    ) from error
                try:
                    self._model = YOLO(self.model_name)
                except Exception as error:
                    raise RuntimeError(
                        f"Could not load YOLO model '{self.model_name}': {error}"
                    ) from error
        return self._model

    def detect(self, frame):
        """Return vehicle detections as class, confidence, and pixel bounding box."""
        model = self._load_model()
        try:
            results = model.predict(
                source=frame,
                conf=self.confidence,
                verbose=False,
                device="cpu",
            )
        except Exception as error:
            raise RuntimeError(f"YOLO inference failed: {error}") from error
        detections = []
        result_item = next(iter(results), None)
        if result_item is None:
            return detections
        result = cast(Any, result_item)
        names = result.names
        boxes = result.boxes
        if boxes is None:
            return detections
        for box in boxes:
            class_id = int(box.cls[0].item())
            vehicle_class = names[class_id]
            if vehicle_class not in VEHICLE_CLASSES:
                continue
            coordinates = box.xyxy[0].tolist()
            detections.append(
                {
                    "class": vehicle_class,
                    "confidence": float(box.conf[0].item()),
                    "bbox": [int(round(value)) for value in coordinates],
                }
            )
        return detections
