"""Flask entry point and JSON API for the smart parking dashboard."""

import csv
import hmac
import io
import re
from pathlib import Path
from uuid import uuid4

import cv2
from flask import Flask, Response, jsonify, render_template, request
from werkzeug.utils import secure_filename

import config
from automation import SimulatedGateController
from database import Database
from detector import VehicleDetector
from parking_manager import ParkingManager, placeholder_frame


def create_app(database=None, detector=None, video_dir=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_BYTES
    require_auth = config.REQUIRE_AUTH
    demo_password = config.DEMO_PASSWORD
    if require_auth and not demo_password:
        raise RuntimeError(
            "PARKING_DEMO_PASSWORD must be set when PARKING_REQUIRE_AUTH is enabled."
        )
    upload_dir = Path(video_dir or config.VIDEO_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    database = database or Database(config.DATABASE_PATH, config.load_slots())
    detector = detector or VehicleDetector(config.MODEL_NAME, config.CONFIDENCE_THRESHOLD)
    manager = ParkingManager(database, detector)
    gates = SimulatedGateController()
    app.extensions["parking_database"] = database
    app.extensions["parking_manager"] = manager

    @app.before_request
    def require_demo_password():
        if not require_auth or request.endpoint == "health":
            return None
        authorization = request.authorization
        if authorization and authorization.password and hmac.compare_digest(
            authorization.password, demo_password
        ):
            return None
        return Response(
            "Authentication required.",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="Smart Parking demo"'},
        )

    @app.errorhandler(413)
    def upload_too_large(_error):
        return jsonify({"error": "Video is too large. Maximum upload size is 200 MB."}), 413

    @app.get("/")
    def dashboard():
        return render_template("index.html")

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "smart-parking"})

    @app.get("/api/dashboard")
    def dashboard_data():
        stats = database.dashboard_stats()
        samples = _sample_videos(upload_dir)
        return jsonify(
            {
                **stats,
                "video": manager.status(),
                "default_video": samples[0].name if samples else None,
                "gates": gates.status(stats),
                "slots": database.slots_status(),
                "active_bookings": database.active_bookings(),
                "detections": manager.latest_detections(),
                "recent_activity": database.recent_events(8),
                "recent_entries": database.recent_events(8, "entry"),
                "recent_exits": database.recent_events(8, "exit"),
            }
        )

    @app.get("/api/slots")
    def slots():
        return jsonify({"slots": database.slots_status()})

    @app.get("/api/availability")
    def availability():
        return jsonify(database.dashboard_stats())

    @app.get("/api/detections")
    def detections():
        return jsonify(
            {
                "detections": manager.latest_detections(),
                "records": database.recent_detections(_query_limit()),
            }
        )

    @app.get("/api/records/<record_type>")
    def records(record_type):
        if record_type not in {"entry", "exit", "activity"}:
            return jsonify({"error": "Record type must be entry, exit, or activity."}), 400
        return jsonify({"records": database.recent_events(_query_limit(), record_type)})

    @app.get("/api/automation")
    def automation_status():
        return jsonify(gates.status(database.dashboard_stats()))

    @app.get("/api/video/status")
    def video_status():
        return jsonify(manager.status())

    @app.get("/api/video/samples")
    def sample_videos():
        videos = _sample_videos(upload_dir)
        return jsonify(
            {
                "videos": [path.name for path in videos],
                "default_video": videos[0].name if videos else None,
            }
        )

    @app.post("/api/video/upload")
    def upload_video():
        video_file = request.files.get("video")
        if video_file is None or not video_file.filename:
            return jsonify({"error": "Select a video file to upload."}), 400
        safe_name = secure_filename(video_file.filename)
        extension = Path(safe_name).suffix.lower()
        if extension not in config.ALLOWED_VIDEO_EXTENSIONS:
            return jsonify({"error": "Unsupported video format. Use MP4, AVI, MOV, or MKV."}), 400
        stored_name = f"{uuid4().hex}_{safe_name}"
        destination = upload_dir / stored_name
        video_file.save(destination)
        if destination.stat().st_size == 0:
            destination.unlink(missing_ok=True)
            return jsonify({"error": "The uploaded file is empty."}), 400
        capture = cv2.VideoCapture(str(destination))
        valid_video = capture.isOpened()
        capture.release()
        if not valid_video:
            destination.unlink(missing_ok=True)
            return jsonify({"error": "The uploaded file could not be opened as a video."}), 400
        database.log_activity("upload", f"Uploaded video {safe_name}.")
        return jsonify({"message": "Video uploaded and validated.", "filename": stored_name}), 201

    @app.post("/api/video/start")
    def start_video():
        body = request.get_json(silent=True) or {}
        filename = body.get("filename")
        if filename:
            safe_name = secure_filename(filename)
            path = upload_dir / safe_name
            if path.parent.resolve() != upload_dir.resolve():
                return jsonify({"error": "Invalid video filename."}), 400
        else:
            uploaded = sorted(
                (
                    candidate
                    for candidate in upload_dir.iterdir()
                    if candidate.is_file()
                    and candidate.suffix.lower() in config.ALLOWED_VIDEO_EXTENSIONS
                ),
                key=lambda candidate: candidate.stat().st_mtime,
                reverse=True,
            )
            path = uploaded[0] if uploaded else None
        if path is None:
            return jsonify({"error": "Upload a video before starting processing."}), 400
        try:
            manager.start(path)
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"message": "Video processing started.", "video": manager.status()}), 202

    @app.post("/api/video/control/<action>")
    def control_video(action):
        actions = {"pause": manager.pause, "resume": manager.resume, "stop": manager.stop}
        if action not in actions:
            return jsonify({"error": "Action must be pause, resume, or stop."}), 400
        try:
            actions[action]()
        except ValueError as error:
            return jsonify({"error": str(error)}), 409
        return jsonify({"message": f"Video {action} requested.", "video": manager.status()})

    @app.post("/api/bookings")
    def create_booking():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Send booking details as a JSON object."}), 400

        fields = ("slot_id", "vehicle_number", "driver_name", "phone", "vehicle_type")
        if any(not isinstance(body.get(field), str) or not body[field].strip() for field in fields):
            return jsonify({"error": "Complete all booking fields before submitting."}), 400

        slot_id = body["slot_id"].strip()
        vehicle_number = body["vehicle_number"].strip().upper()
        driver_name = body["driver_name"].strip()
        phone = body["phone"].strip()
        vehicle_type = body["vehicle_type"].strip().lower()
        if len(vehicle_number) > 20 or len(driver_name) > 100 or len(phone) > 24:
            return jsonify({"error": "One or more booking fields are too long."}), 400
        phone_digits = re.sub(r"\D", "", phone)
        if not re.fullmatch(r"[+0-9()\-\s]{7,24}", phone) or not 7 <= len(phone_digits) <= 15:
            return jsonify({"error": "Enter a valid phone number with 7 to 15 digits."}), 400
        if vehicle_type not in {"car", "motorcycle", "bus", "truck"}:
            return jsonify({"error": "Choose a supported vehicle type."}), 400
        try:
            booking = database.book_slot(
                slot_id, vehicle_number, driver_name, phone, vehicle_type
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 409
        return jsonify({"booking": booking}), 201

    @app.post("/api/bookings/<booking_id>/checkout")
    def checkout_booking(booking_id):
        try:
            booking = database.checkout_booking(booking_id)
        except ValueError as error:
            return jsonify({"error": str(error)}), 409
        return jsonify({"booking": booking})

    @app.get("/api/logs.csv")
    def export_logs():
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            ["Event", "Booking ID", "Slot", "Vehicle Type", "Vehicle Number", "Occurred At", "Fee (Rs)"]
        )
        for event in database.export_events():
            writer.writerow(
                [
                    event["event_type"],
                    event["booking_id"] or "",
                    event["slot_id"],
                    event["vehicle_class"],
                    event["vehicle_number"] or "",
                    event["occurred_at"],
                    event["amount"] if event["amount"] is not None else "",
                ]
            )
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=smart-parking-logs.csv"},
        )

    @app.get("/video_feed")
    def video_feed():
        def generate():
            while True:
                jpeg = manager.frame_jpeg() or placeholder_frame()
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                import time

                time.sleep(0.1)

        return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")

    return app


def _query_limit():
    raw_limit = request.args.get("limit", "20")
    try:
        return max(1, min(int(raw_limit), 100))
    except ValueError:
        return 20


def _sample_videos(video_dir):
    """Return local MP4 samples, preferring the bundled synthetic demonstration."""
    return sorted(
        (
            path
            for path in video_dir.iterdir()
            if path.is_file() and path.suffix.lower() == ".mp4"
        ),
        key=lambda path: (path.name.lower() != "sample_parking.mp4", path.name.lower()),
    )


app = create_app()


if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, threaded=True, debug=False)
