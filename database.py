"""SQLite persistence for parking slots, detections, events, and activity."""

import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path, slots):
        self.path = Path(path)
        self.slots = slots
        self.initialize()

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS parking_slots (
                    slot_id TEXT PRIMARY KEY,
                    polygon_json TEXT NOT NULL,
                    occupied INTEGER NOT NULL DEFAULT 0 CHECK (occupied IN (0, 1)),
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vehicle_detections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    vehicle_class TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    x1 INTEGER NOT NULL,
                    y1 INTEGER NOT NULL,
                    x2 INTEGER NOT NULL,
                    y2 INTEGER NOT NULL,
                    detected_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS entry_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slot_id TEXT NOT NULL REFERENCES parking_slots(slot_id),
                    vehicle_class TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS exit_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slot_id TEXT NOT NULL REFERENCES parking_slots(slot_id),
                    vehicle_class TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activity_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bookings (
                    booking_id TEXT PRIMARY KEY,
                    slot_id TEXT NOT NULL REFERENCES parking_slots(slot_id),
                    vehicle_number TEXT NOT NULL,
                    driver_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    vehicle_type TEXT NOT NULL,
                    entry_time TEXT NOT NULL,
                    exited_at TEXT,
                    amount INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'checked_out'))
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_active_booking_slot
                    ON bookings(slot_id) WHERE status = 'active';
                CREATE INDEX IF NOT EXISTS idx_detections_time ON vehicle_detections(detected_at);
                CREATE INDEX IF NOT EXISTS idx_activity_time ON activity_logs(occurred_at);
                """
            )
            for slot in self.slots:
                connection.execute(
                    """
                    INSERT INTO parking_slots (slot_id, polygon_json, occupied, updated_at)
                    VALUES (?, ?, 0, ?)
                    ON CONFLICT(slot_id) DO UPDATE SET polygon_json = excluded.polygon_json
                    """,
                    (slot["slot_id"], json.dumps(slot["polygon"]), utc_now()),
                )
    def slots_status(self):
        configured_ids = [slot["slot_id"] for slot in self.slots]
        placeholders = ",".join("?" for _ in configured_ids)
        with self.connect() as connection:
            return [
                {
                    "slot_id": row["slot_id"],
                    "polygon": json.loads(row["polygon_json"]),
                    "occupied": bool(row["occupied"]),
                    "status": (
                        "occupied"
                        if row["occupied"]
                        else "reserved"
                        if row["booking_id"]
                        else "available"
                    ),
                    "updated_at": row["updated_at"],
                    "booking_id": row["booking_id"],
                    "vehicle_type": row["vehicle_type"],
                    "entry_time": row["entry_time"],
                }
                for row in connection.execute(
                    f"""
                    SELECT parking_slots.*,
                           bookings.booking_id,
                           bookings.vehicle_type,
                           bookings.entry_time
                    FROM parking_slots
                    LEFT JOIN bookings
                        ON bookings.slot_id = parking_slots.slot_id
                        AND bookings.status = 'active'
                    WHERE parking_slots.slot_id IN ({placeholders})
                    ORDER BY parking_slots.slot_id
                    """,
                    configured_ids,
                ).fetchall()
            ]

    def set_slot_status(self, slot_id, occupied, vehicle_class="vehicle"):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT occupied FROM parking_slots WHERE slot_id = ?", (slot_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown parking slot: {slot_id}")
            old_value = bool(row["occupied"])
            if old_value == bool(occupied):
                return False
            timestamp = utc_now()
            connection.execute(
                "UPDATE parking_slots SET occupied = ?, updated_at = ? WHERE slot_id = ?",
                (int(occupied), timestamp, slot_id),
            )
            if occupied:
                connection.execute(
                    "INSERT INTO entry_records (slot_id, vehicle_class, occurred_at) VALUES (?, ?, ?)",
                    (slot_id, vehicle_class, timestamp),
                )
                message = f"{vehicle_class.title()} detected entering slot {slot_id}."
                event_type = "entry"
            else:
                connection.execute(
                    "INSERT INTO exit_records (slot_id, vehicle_class, occurred_at) VALUES (?, ?, ?)",
                    (slot_id, vehicle_class, timestamp),
                )
                message = f"Slot {slot_id} became available."
                event_type = "exit"
            connection.execute(
                "INSERT INTO activity_logs (event_type, message, occurred_at) VALUES (?, ?, ?)",
                (event_type, message, timestamp),
            )
            return True

    def add_detections(self, detections):
        if not detections:
            return
        timestamp = utc_now()
        with self.connect() as connection:
            connection.executemany(
                """
                INSERT INTO vehicle_detections
                (vehicle_class, confidence, x1, y1, x2, y2, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        detection["class"],
                        float(detection["confidence"]),
                        *[int(value) for value in detection["bbox"]],
                        timestamp,
                    )
                    for detection in detections
                ],
            )

    def log_activity(self, event_type, message):
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO activity_logs (event_type, message, occurred_at) VALUES (?, ?, ?)",
                (event_type, message, utc_now()),
            )

    def dashboard_stats(self):
        configured_ids = [slot["slot_id"] for slot in self.slots]
        placeholders = ",".join("?" for _ in configured_ids)
        with self.connect() as connection:
            total = len(configured_ids)
            occupied = connection.execute(
                f"SELECT COUNT(*) FROM parking_slots WHERE occupied = 1 AND slot_id IN ({placeholders})",
                configured_ids,
            ).fetchone()[0]
            reserved = connection.execute(
                f"""
                SELECT COUNT(*)
                FROM bookings
                JOIN parking_slots ON parking_slots.slot_id = bookings.slot_id
                WHERE bookings.status = 'active'
                    AND parking_slots.occupied = 0
                    AND bookings.slot_id IN ({placeholders})
                """,
                configured_ids,
            ).fetchone()[0]
            detection_count = connection.execute(
                "SELECT COUNT(*) FROM vehicle_detections"
            ).fetchone()[0]
            vehicle_rows = connection.execute(
                """
                SELECT vehicle_class, COUNT(*) AS count
                FROM vehicle_detections
                GROUP BY vehicle_class
                """
            ).fetchall()
        available = total - occupied - reserved
        vehicle_breakdown = {
            "car": 0,
            "motorcycle": 0,
            "bus": 0,
            "truck": 0,
        }
        for row in vehicle_rows:
            if row["vehicle_class"] in vehicle_breakdown:
                vehicle_breakdown[row["vehicle_class"]] = row["count"]
        return {
            "total_spaces": total,
            "available_spaces": available,
            "occupied_spaces": occupied,
            "reserved_spaces": reserved,
            "occupancy_percent": round(((occupied + reserved) / total) * 100, 1) if total else 0,
            "is_full": total > 0 and available == 0,
            "detection_records": detection_count,
            "vehicle_breakdown": vehicle_breakdown,
        }

    def active_bookings(self):
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT booking_id, slot_id, vehicle_number, driver_name,
                       vehicle_type, entry_time
                FROM bookings
                WHERE status = 'active'
                ORDER BY entry_time DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def book_slot(self, slot_id, vehicle_number, driver_name, phone, vehicle_type):
        booking_id = f"PK-{datetime.now(timezone.utc):%Y%m%d}-{uuid4().hex[:8].upper()}"
        entry_time = utc_now()
        try:
            with self.connect() as connection:
                slot = connection.execute(
                    "SELECT occupied FROM parking_slots WHERE slot_id = ?", (slot_id,)
                ).fetchone()
                if slot is None:
                    raise ValueError(f"Unknown parking slot: {slot_id}")
                if slot["occupied"]:
                    raise ValueError(f"Slot {slot_id} is occupied and cannot be booked.")
                connection.execute(
                    """
                    INSERT INTO bookings
                    (booking_id, slot_id, vehicle_number, driver_name, phone, vehicle_type, entry_time)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (booking_id, slot_id, vehicle_number, driver_name, phone, vehicle_type, entry_time),
                )
                connection.execute(
                    """
                    INSERT INTO entry_records (slot_id, vehicle_class, occurred_at)
                    VALUES (?, ?, ?)
                    """,
                    (slot_id, vehicle_type, entry_time),
                )
                connection.execute(
                    """
                    INSERT INTO activity_logs (event_type, message, occurred_at)
                    VALUES ('booking', ?, ?)
                    """,
                    (f"{vehicle_type.title()} booked slot {slot_id} ({booking_id}).", entry_time),
                )
        except sqlite3.IntegrityError as error:
            if "idx_active_booking_slot" in str(error) or "UNIQUE constraint failed" in str(error):
                raise ValueError(f"Slot {slot_id} has just been reserved. Choose another slot.") from error
            raise
        return {
            "booking_id": booking_id,
            "slot_id": slot_id,
            "vehicle_number": vehicle_number,
            "driver_name": driver_name,
            "vehicle_type": vehicle_type,
            "entry_time": entry_time,
            "status": "active",
        }

    def checkout_booking(self, booking_id):
        with self.connect() as connection:
            booking = connection.execute(
                "SELECT * FROM bookings WHERE booking_id = ? AND status = 'active'",
                (booking_id,),
            ).fetchone()
            if booking is None:
                raise ValueError("No active booking was found for this Booking ID.")
            exited_at = utc_now()
            elapsed = max(
                0,
                (
                    datetime.fromisoformat(exited_at)
                    - datetime.fromisoformat(booking["entry_time"])
                ).total_seconds(),
            )
            hours = max(1, math.ceil(elapsed / 3600))
            amount = max(30, hours * 30)
            updated = connection.execute(
                """
                UPDATE bookings
                SET status = 'checked_out', exited_at = ?, amount = ?
                WHERE booking_id = ? AND status = 'active'
                """,
                (exited_at, amount, booking_id),
            )
            if updated.rowcount != 1:
                raise ValueError("This booking has already been checked out.")
            connection.execute(
                """
                UPDATE parking_slots
                SET occupied = 0, updated_at = ?
                WHERE slot_id = ?
                """,
                (exited_at, booking["slot_id"]),
            )
            connection.execute(
                """
                INSERT INTO exit_records (slot_id, vehicle_class, occurred_at)
                VALUES (?, ?, ?)
                """,
                (booking["slot_id"], booking["vehicle_type"], exited_at),
            )
            connection.execute(
                """
                INSERT INTO activity_logs (event_type, message, occurred_at)
                VALUES ('checkout', ?, ?)
                """,
                (
                    f"Booking {booking_id} checked out of slot {booking['slot_id']}. Fee: Rs {amount}.",
                    exited_at,
                ),
            )
        return {
            "booking_id": booking["booking_id"],
            "slot_id": booking["slot_id"],
            "vehicle_number": booking["vehicle_number"],
            "driver_name": booking["driver_name"],
            "vehicle_type": booking["vehicle_type"],
            "entry_time": booking["entry_time"],
            "exited_at": exited_at,
            "hours": hours,
            "amount": amount,
            "status": "checked_out",
        }

    def export_events(self):
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT event_type, booking_id, slot_id, vehicle_class, vehicle_number,
                       occurred_at, amount
                FROM (
                    SELECT 'entry' AS event_type, bookings.booking_id, entries.slot_id,
                           entries.vehicle_class, bookings.vehicle_number,
                           entries.occurred_at, NULL AS amount
                    FROM entry_records AS entries
                    LEFT JOIN bookings ON bookings.slot_id = entries.slot_id
                        AND bookings.entry_time = entries.occurred_at
                    UNION ALL
                    SELECT 'exit' AS event_type, bookings.booking_id, exits.slot_id,
                           exits.vehicle_class, bookings.vehicle_number,
                           exits.occurred_at, bookings.amount
                    FROM exit_records AS exits
                    LEFT JOIN bookings ON bookings.slot_id = exits.slot_id
                        AND bookings.exited_at = exits.occurred_at
                )
                ORDER BY occurred_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def recent_detections(self, limit=20):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM vehicle_detections ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "class": row["vehicle_class"],
                "confidence": row["confidence"],
                "bbox": [row["x1"], row["y1"], row["x2"], row["y2"]],
                "detected_at": row["detected_at"],
            }
            for row in rows
        ]

    def recent_events(self, limit=20, event_type=None):
        table = {
            "entry": "entry_records",
            "exit": "exit_records",
            "activity": "activity_logs",
        }.get(event_type if event_type is not None else "", "activity_logs")
        with self.connect() as connection:
            if table == "activity_logs":
                rows = connection.execute(
                    "SELECT id, event_type, message, occurred_at FROM activity_logs ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [dict(row) for row in rows]
            rows = connection.execute(
                f"""
                SELECT id, slot_id, vehicle_class, occurred_at
                FROM {table} ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]
