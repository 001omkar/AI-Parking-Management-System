"""Generate a short, original synthetic parking-lot MP4 for local demonstrations."""

from pathlib import Path

import cv2
import numpy as np


WIDTH = 640
HEIGHT = 360
FPS = 10
DURATION_SECONDS = 12
OUTPUT = Path(__file__).resolve().parent / "sample_parking.mp4"

SLOTS = [
    (0.08, 0.56, 0.27, 0.91), (0.29, 0.56, 0.48, 0.91),
    (0.50, 0.56, 0.69, 0.91), (0.71, 0.56, 0.90, 0.91),
    (0.08, 0.16, 0.27, 0.49), (0.29, 0.16, 0.48, 0.49),
    (0.50, 0.16, 0.69, 0.49), (0.71, 0.16, 0.90, 0.49),
    (0.08, 0.05, 0.18, 0.13), (0.22, 0.05, 0.32, 0.13),
    (0.36, 0.05, 0.46, 0.13), (0.50, 0.05, 0.60, 0.13),
]


def _rounded_rectangle(image, start, end, color, radius=8, thickness=-1):
    x1, y1 = start
    x2, y2 = end
    if thickness < 0:
        cv2.rectangle(image, (x1 + radius, y1), (x2 - radius, y2), color, -1, cv2.LINE_AA)
        cv2.rectangle(image, (x1, y1 + radius), (x2, y2 - radius), color, -1, cv2.LINE_AA)
        for center in ((x1 + radius, y1 + radius), (x2 - radius, y1 + radius),
                       (x1 + radius, y2 - radius), (x2 - radius, y2 - radius)):
            cv2.circle(image, center, radius, color, -1, cv2.LINE_AA)
    else:
        cv2.rectangle(image, start, end, color, thickness, cv2.LINE_AA)


def draw_car(frame, center, color):
    x, y = center
    shadow = (18, 20, 21)
    glass = (36, 48, 55)
    tire = (20, 21, 22)
    cv2.ellipse(frame, (x, y + 3), (43, 25), 0, 0, 360, shadow, -1, cv2.LINE_AA)
    for wheel_x in (x - 26, x + 26):
        for wheel_y in (y - 19, y + 19):
            _rounded_rectangle(frame, (wheel_x - 8, wheel_y - 4), (wheel_x + 8, wheel_y + 4), tire, 3)
    body = np.asarray([
        [x - 42, y - 11], [x - 35, y - 20], [x - 20, y - 24],
        [x + 25, y - 24], [x + 38, y - 17], [x + 44, y - 9],
        [x + 44, y + 9], [x + 36, y + 18], [x + 22, y + 23],
        [x - 21, y + 23], [x - 36, y + 17], [x - 42, y + 9],
    ], dtype=np.int32)
    cv2.fillPoly(frame, [body], color, cv2.LINE_AA)
    cv2.polylines(frame, [body], True, (178, 185, 190), 1, cv2.LINE_AA)
    _rounded_rectangle(frame, (x - 25, y - 16), (x + 26, y + 16), (105, 117, 121), 10)
    _rounded_rectangle(frame, (x - 18, y - 13), (x - 3, y + 13), glass, 5)
    _rounded_rectangle(frame, (x + 5, y - 13), (x + 20, y + 13), glass, 5)
    cv2.line(frame, (x + 1, y - 14), (x + 1, y + 14), (172, 181, 184), 1, cv2.LINE_AA)
    cv2.line(frame, (x - 37, y - 7), (x - 40, y - 5), (220, 226, 190), 2, cv2.LINE_AA)
    cv2.line(frame, (x - 37, y + 7), (x - 40, y + 5), (220, 226, 190), 2, cv2.LINE_AA)
    cv2.line(frame, (x + 39, y - 7), (x + 42, y - 5), (70, 70, 220), 2, cv2.LINE_AA)
    cv2.line(frame, (x + 39, y + 7), (x + 42, y + 5), (70, 70, 220), 2, cv2.LINE_AA)


def render_frame(frame_number):
    frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    frame[:] = (54, 59, 62)
    for y in range(HEIGHT):
        shade = max(0, 9 - y // 42)
        frame[y, :, :] = np.minimum(frame[y, :, :].astype(np.int16) + shade, 255)
    cv2.rectangle(frame, (0, 0), (WIDTH, 22), (25, 34, 43), -1)
    cv2.putText(frame, "SYNTHETIC PARKING LOT  |  DEMO VIDEO", (12, 16),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, (220, 229, 236), 1, cv2.LINE_AA)

    for index, (left, top, right, bottom) in enumerate(SLOTS):
        x1, y1 = round(left * WIDTH), round(top * HEIGHT)
        x2, y2 = round(right * WIDTH), round(bottom * HEIGHT)
        cv2.rectangle(frame, (x1, y1), (x2, y2), (157, 167, 162), 1, cv2.LINE_AA)
        if index < 8:
            cv2.putText(frame, f"{index + 1:02d}", (x1 + 4, y1 + 14),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.32, (186, 192, 182), 1, cv2.LINE_AA)

    cv2.line(frame, (0, 190), (WIDTH, 190), (96, 101, 98), 1, cv2.LINE_AA)
    for x in range(16, WIDTH, 48):
        cv2.line(frame, (x, 184), (x + 23, 184), (179, 177, 152), 2, cv2.LINE_AA)
    cv2.line(frame, (0, 51), (WIDTH, 51), (96, 101, 98), 1, cv2.LINE_AA)

    approach = min(frame_number, 24) / 24
    arriving_x = round(18 + approach * 90)
    draw_car(frame, (arriving_x, 265), (142, 155, 162))
    draw_car(frame, (382, 265), (58, 105, 165))
    draw_car(frame, (247, 118), (150, 72, 57))
    cv2.putText(frame, "Computer-generated footage - no real people or vehicles",
                (11, HEIGHT - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.31, (205, 211, 210), 1, cv2.LINE_AA)
    return frame


def generate_sample_video(output=OUTPUT):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(
        str(output), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (WIDTH, HEIGHT)
    )
    if not writer.isOpened():
        raise RuntimeError(
            "OpenCV could not create an MP4 file. Install an OpenCV build with mp4v support."
        )
    try:
        for frame_number in range(FPS * DURATION_SECONDS):
            writer.write(render_frame(frame_number))
    finally:
        writer.release()

    capture = cv2.VideoCapture(str(output))
    try:
        if not capture.isOpened():
            raise RuntimeError(f"Generated MP4 cannot be opened: {output}")
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if frame_count < 1:
            raise RuntimeError(f"Generated MP4 contains no readable frames: {output}")
    finally:
        capture.release()
    return output


if __name__ == "__main__":
    print(f"Generated synthetic parking video: {generate_sample_video()}")
