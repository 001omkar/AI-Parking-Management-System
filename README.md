# AI-Based Smart Parking Management System

A local college-project demo that reads an uploaded/recorded parking video, detects vehicles with YOLOv8 Nano, maps detections to configurable parking areas, and shows persisted occupancy and event records in a Flask dashboard. **A webcam is not required. Gate status is simulated; no physical gate or barrier is controlled.**

## What is included

- Flask web dashboard and JSON REST API.
- OpenCV frame-by-frame video playback from uploaded MP4, AVI, MOV, or MKV files.
- Lazy-loaded Ultralytics YOLOv8 Nano detection for cars, buses, trucks, and motorcycles.
- Twelve normalized demo parking polygons in `parking_slots.json`; edit IDs and points to fit a camera view.
- Debounced vehicle-to-slot assignment, current occupancy, SQLite detections, entry/exit history, and activity log.
- Responsive admin CCTV monitor and driver booking portal with available, occupied, and reserved slot states.
- SQLite-backed parking reservations, digital booking passes, checkout billing at Rs 30/hour (minimum Rs 30), and entry/exit CSV export.
- Live Chart.js occupancy and detected vehicle-type analytics, simulated entry/exit gates, and full-capacity alert.
- Unit/integration tests and an original synthetic parking-lot MP4 with its generator.

## Requirements

- Windows 10/11, Python 3.10 or newer (Python 3.11 is recommended for broadest AI-library compatibility).
- Internet access for the initial dependency installation and first YOLO weight download.
- CPU works; a GPU is not required. Video processing speed depends on computer and video resolution.
- No webcam is used or required.

The first real inference may download the official `yolov8n.pt` model weights through Ultralytics. Keep a working internet connection for that first run. If that model download is unavailable, the dashboard/API remain usable and processing reports the model error instead of pretending detection succeeded.

## Install and run on Windows

1. Open this `smart_parking_system` folder in VS Code.
2. Open **Terminal → New Terminal** and run:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

   If PowerShell blocks activation, use the included `run.bat` instead; it creates and activates the environment for you.

3. Start the server:

   ```powershell
   python app.py
   ```

   Or double-click `run.bat`.

4. Open **http://127.0.0.1:5000**. In **Admin CCTV Monitor**, use **Load Sample Video** to start the default MP4 found in `videos/`, or **Upload video** to select your own parking clip and then choose **Start processing**. The first YOLO initialization can take a while. Pause, resume, and stop controls operate on the selected file.
5. Open **Driver Booking Portal** to reserve an available slot. Complete the driver and vehicle details to receive a digital parking pass. Select **Checkout & Billing** on an active booking to close the visit and calculate the fee.
6. To stop the local server, focus its terminal and press **Ctrl+C**.

Uploaded video files and the SQLite database are stored under `videos/` and `database/`. These are local application data and should not be published with personal footage.

## Show the project on a phone or another laptop

For an in-person demo, connect the laptop and phone to the same trusted Wi-Fi network, then run `run_lan.bat`. Use the laptop's Wi-Fi IPv4 address printed in the terminal and open `http://<laptop-ip>:5000` on the other device. If Windows Firewall prompts you, allow Python on **Private networks** only. Keep the terminal open while presenting.

This shares the app only on the local network; it is not a public internet URL. The LAN launcher does not enable password protection, so do not expose port 5000 through your router or a public tunnel. The Render Blueprint enables a shared password prompt, but persistent storage is still needed if bookings and uploads must survive service restarts.

## Deploy a protected preview on Render

This is a Flask app, not a Streamlit app. The included `render.yaml` configures a Render Python web service with Gunicorn, a health check, and HTTP Basic password protection. The browser asks for a username and password; use any username and the `PARKING_DEMO_PASSWORD` value configured privately in Render. The password is not stored in the repository.

1. Review the files selected for GitHub. `.gitignore` excludes the local SQLite database, uploaded videos, YOLO weights, Python environments, and the project report; only the generated synthetic sample video is included.
2. Create/connect a GitHub repository and deploy its `render.yaml` Blueprint on Render. When prompted, set a strong `PARKING_DEMO_PASSWORD` in Render; do not put it in a source file or commit.
3. After the build succeeds, open the Render-provided `onrender.com` address. The browser's authentication prompt protects the dashboard and APIs. `/api/health` remains public for Render's health check.

This Blueprint intentionally uses Render's Free plan and `/tmp` for the database and uploaded videos. Free services can sleep, and local files are lost when they restart, sleep, or redeploy; bookings and uploads are therefore temporary. Free instances may also lack enough memory for YOLO/PyTorch. The first detection downloads `yolov8n.pt`, so model loading may be slow or fail on a limited instance. For reliable AI processing or persistent data, use a paid instance with persistent storage or move data to a managed database and object storage.

The password prompt is a shared demo gate, not a complete customer-account system. Do not use real customer data or treat this academic demo as a production parking/payment service.

## Verify the project

From this directory, run:

```powershell
python -m unittest discover -s tests -v
python -c "import app, config, database, detector, parking_manager, automation; print('All project imports passed')"
```

Tests use a generated short AVI and a fake detector; they do not claim real-world accuracy. The bundled MP4 is synthetic artwork, not real surveillance footage. Use an actual permitted parking video to evaluate the real model.

## API reference

All APIs return JSON except the dashboard HTML and MJPEG video stream.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| GET | `/api/dashboard` | Statistics, slots, detections, video/gate status, and recent records |
| GET | `/api/availability` | Total, occupied, available, percent, and full flag |
| GET | `/api/slots` | Configured slot polygons and states |
| GET | `/api/detections?limit=20` | Latest frame detections and persisted detection records |
| GET | `/api/records/entry?limit=20` | Entry history |
| GET | `/api/records/exit?limit=20` | Exit history |
| GET | `/api/records/activity?limit=20` | System activity |
| GET | `/api/automation` | Simulated gate and capacity status |
| GET | `/api/video/status` | Video worker status |
| GET | `/api/video/samples` | MP4 files discovered in `videos/` and the default sample |
| POST | `/api/video/upload` | Multipart form field `video`; validates extension and video readability |
| POST | `/api/video/start` | Start latest uploaded file, or JSON `{"filename":"stored_upload_name.mp4"}` |
| POST | `/api/video/control/pause` | Pause a running video |
| POST | `/api/video/control/resume` | Resume a paused video |
| POST | `/api/video/control/stop` | Stop processing |
| POST | `/api/bookings` | Reserve an available slot with vehicle and driver details |
| POST | `/api/bookings/<booking_id>/checkout` | Close an active booking and calculate its fee |
| GET | `/api/logs.csv` | Download parking entry and exit history as CSV |
| GET | `/video_feed` | Processed MJPEG stream |

`limit` is clamped between 1 and 100. Upload limit is 200 MB. Parking is billed in whole hours at Rs 30/hour, with a Rs 30 minimum. Analytics and bookings are local demonstration features; this application does not process payments.

## Configure slot polygons

Edit `parking_slots.json`. Each polygon uses points in normalized `[x, y]` coordinates from `0.0` to `1.0`, relative to the frame's width and height. For example, `[0.1, 0.2]` means 10% from the left and 20% from the top. Add at least three points per slot, use unique slot IDs, then restart the app. Place each polygon around the part of the parked vehicle where its detected box center is expected to fall. The included layout is only a generic demonstration and must be calibrated for the camera/video.

Optional environment settings:

| Variable | Default | Description |
|---|---|---|
| `YOLO_MODEL` | `yolov8n.pt` | Ultralytics model path/name |
| `YOLO_CONFIDENCE` | `0.35` | Minimum detection confidence |
| `PARKING_DATABASE` | `database/parking.db` | SQLite database path |
| `PARKING_VIDEO_DIR` | `videos/` | Video upload/sample directory |
| `PARKING_REQUIRE_AUTH` | `false` | Require the shared HTTP Basic password |
| `PARKING_DEMO_PASSWORD` | unset | Password used when shared-password protection is enabled |

## Project map

```text
smart_parking_system/
  app.py                    Flask routes and server
  config.py                 Paths, settings, and slot validation
  database.py               SQLite schema and persistence
  detector.py               Lazy YOLOv8 vehicle inference
  parking_manager.py        Video worker, visualization, slot assignment
  automation.py             Explicitly simulated gate status
  parking_slots.json        Editable slot polygons
  requirements.txt
  run.bat
  templates/index.html
  static/css/style.css
  static/js/dashboard.js
  static/images/parking-logo.svg
  videos/sample_parking.mp4  Synthetic demo clip
  videos/generate_sample_video.py
  videos/                    Uploaded files
  models/                    Optional model storage
  database/                  Persistent SQLite data
  tests/test_core.py
```

## Known limitations

- Slot polygons and camera angle need manual calibration; this demo uses the center of each detected bounding box and does not perform tracking or license-plate recognition.
- Small, occluded, unusual, or poorly lit vehicles may be missed or classified incorrectly. Detection results must be validated for any real deployment.
- YOLO weights download on first use; the included unit tests mock the model and do not assess detection quality.
- The gate module only reports a simulated OPEN/CLOSED state; it has no actuator integration.
- The bundled video is a computer-generated illustration, not real parking footage. Use your own authorized footage to evaluate real vehicle detection.
- This academic demo has not been tested or certified for real-world safety, payment, access-control, or production operation.
