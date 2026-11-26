"""Application configuration and parking-slot loading."""

import json
import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATABASE_DIR = BASE_DIR / "database"
VIDEO_DIR = Path(os.environ.get("PARKING_VIDEO_DIR", BASE_DIR / "videos"))
MODEL_DIR = BASE_DIR / "models"
DATABASE_PATH = Path(os.environ.get("PARKING_DATABASE", DATABASE_DIR / "parking.db"))
HOST = os.environ.get("PARKING_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", os.environ.get("PARKING_PORT", "5000")))
MODEL_NAME = os.environ.get("YOLO_MODEL", "yolov8n.pt")
CONFIDENCE_THRESHOLD = float(os.environ.get("YOLO_CONFIDENCE", "0.35"))
REQUIRE_AUTH = os.environ.get("PARKING_REQUIRE_AUTH", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
DEMO_PASSWORD = os.environ.get("PARKING_DEMO_PASSWORD")
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}
SLOT_CONFIG_PATH = BASE_DIR / "parking_slots.json"
DEFAULT_SLOTS = [
    {"slot_id": "A1", "polygon": [[0.08, 0.56], [0.27, 0.56], [0.27, 0.91], [0.08, 0.91]]},
    {"slot_id": "A2", "polygon": [[0.29, 0.56], [0.48, 0.56], [0.48, 0.91], [0.29, 0.91]]},
    {"slot_id": "A3", "polygon": [[0.50, 0.56], [0.69, 0.56], [0.69, 0.91], [0.50, 0.91]]},
    {"slot_id": "A4", "polygon": [[0.71, 0.56], [0.90, 0.56], [0.90, 0.91], [0.71, 0.91]]},
    {"slot_id": "B1", "polygon": [[0.08, 0.16], [0.27, 0.16], [0.27, 0.49], [0.08, 0.49]]},
    {"slot_id": "B2", "polygon": [[0.29, 0.16], [0.48, 0.16], [0.48, 0.49], [0.29, 0.49]]},
    {"slot_id": "B3", "polygon": [[0.50, 0.16], [0.69, 0.16], [0.69, 0.49], [0.50, 0.49]]},
    {"slot_id": "B4", "polygon": [[0.71, 0.16], [0.90, 0.16], [0.90, 0.49], [0.71, 0.49]]},
    {"slot_id": "C1", "polygon": [[0.08, 0.05], [0.18, 0.05], [0.18, 0.13], [0.08, 0.13]]},
    {"slot_id": "C2", "polygon": [[0.22, 0.05], [0.32, 0.05], [0.32, 0.13], [0.22, 0.13]]},
    {"slot_id": "C3", "polygon": [[0.36, 0.05], [0.46, 0.05], [0.46, 0.13], [0.36, 0.13]]},
    {"slot_id": "C4", "polygon": [[0.50, 0.05], [0.60, 0.05], [0.60, 0.13], [0.50, 0.13]]},
]


def load_slots():
    """Load editable normalized polygons, falling back only when the file is absent."""
    if not SLOT_CONFIG_PATH.exists():
        return DEFAULT_SLOTS
    with SLOT_CONFIG_PATH.open("r", encoding="utf-8") as slot_file:
        slots = json.load(slot_file)
    if not isinstance(slots, list) or not slots:
        raise ValueError("parking_slots.json must contain a non-empty list of slots.")
    seen = set()
    for slot in slots:
        slot_id = slot.get("slot_id")
        polygon = slot.get("polygon")
        if not isinstance(slot_id, str) or not slot_id.strip() or slot_id in seen:
            raise ValueError("Every parking slot must have a unique non-empty slot_id.")
        if not isinstance(polygon, list) or len(polygon) < 3:
            raise ValueError("Each slot polygon must have at least three points.")
        for point in polygon:
            if (
                not isinstance(point, list)
                or len(point) != 2
                or not all(isinstance(value, (int, float)) and 0 <= value <= 1 for value in point)
            ):
                raise ValueError("Slot polygon points must be [x, y] values between 0 and 1.")
        seen.add(slot_id)
    return slots
