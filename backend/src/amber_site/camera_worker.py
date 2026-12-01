"""Motion-gated edge worker. Images stay in memory; the backend receives only events."""

from __future__ import annotations

import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import uuid4

from .camera_events import OBSTRUCTION_CLASSES, OBSTRUCTION_SECONDS, CameraEvent

LOG = logging.getLogger(__name__)
DETECT_INTERVAL = 0.5
PREVIEW_INTERVAL = 0.25
VEHICLES = frozenset({"car", "truck", "bus", "motorcycle"})
PLATE_LABEL = "license_plate"
COCO = (
    "person|bicycle|car|motorcycle|airplane|bus|train|truck|boat|traffic light|fire hydrant|stop sign|parking meter|bench|"
    "bird|cat|dog|horse|sheep|cow|elephant|bear|zebra|giraffe|backpack|umbrella|handbag|tie|suitcase|frisbee|skis|"
    "snowboard|sports ball|kite|baseball bat|baseball glove|skateboard|surfboard|tennis racket|bottle|wine glass|cup|"
    "fork|knife|spoon|bowl|banana|apple|sandwich|orange|broccoli|carrot|hot dog|pizza|donut|cake|chair|couch|"
    "potted plant|bed|dining table|toilet|tv|laptop|mouse|remote|keyboard|cell phone|microwave|oven|toaster|sink|"
    "refrigerator|book|clock|vase|scissors|teddy bear|hair drier|toothbrush"
).split("|")

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    box: Box


def center(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def iou(a: Box, b: Box) -> float:
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union


@dataclass
class Track:
    detection: Detection
    last_seen: float
    anchor: tuple[float, float]
    still_since: float
    id: str = field(default_factory=lambda: uuid4().hex)
    samples: int = 1
    moved: bool = False
    motion_reported: bool = False
    stationary_reported: bool = False
    plate_hits: deque[str] = field(default_factory=lambda: deque(maxlen=4))
    last_plate_read: float = float("-inf")
    plate_reported: bool = False

    def update(self, detection: Detection, now: float) -> None:
        x, y = center(detection.box)
        if (x - self.anchor[0]) ** 2 + (y - self.anchor[1]) ** 2 > 0.02 ** 2:
            self.anchor = (x, y)
            self.still_since = now
            self.moved = True
        if now - self.last_seen > 0.8:
            self.still_since = now
            self.plate_hits.clear()
        self.detection, self.last_seen = detection, now
        self.samples += 1


class MotionSession:
    """One motion episode. Associate objects by class and box overlap; count people per frame."""

    def __init__(self, camera_id: str, zone: str):
        self.camera_id, self.zone = camera_id, zone
        self.id = uuid4().hex
        self.tracks: list[Track] = []
        self.previous_count = self.reported_count = 0

    def update(self, detections: list[Detection], now: float, observed_at: datetime,
               read_plate=None) -> list[CameraEvent]:
        events = []
        people = [d for d in detections if d.label == "person"]
        count = min(len(people), 300)
        if count and count == self.previous_count and count > self.reported_count:
            events.append(CameraEvent(
                event_id=f"{self.id}:people:{count}", camera_id=self.camera_id, zone_code=self.zone,
                kind="people", observed_at=observed_at, count=count, samples=2,
                confidence=min(d.confidence for d in people),
            ))
            self.reported_count = count
        self.previous_count = count
        self.tracks = [track for track in self.tracks if now - track.last_seen <= 1.5]
        available = list(self.tracks)
        plates = [d for d in detections if d.label == PLATE_LABEL]
        plate_candidates = []
        for detection in sorted(detections, key=lambda d: -d.confidence):
            if detection.label in {"person", PLATE_LABEL}:
                continue
            matches = [t for t in available if t.detection.label == detection.label]
            track = max(matches, key=lambda t: iou(t.detection.box, detection.box), default=None)
            if track is None or iou(track.detection.box, detection.box) < 0.2:
                self.tracks.append(Track(detection, now, center(detection.box), now))
                continue
            available.remove(track)
            track.update(detection, now)
            base = dict(camera_id=self.camera_id, zone_code=self.zone, observed_at=observed_at,
                        samples=min(track.samples, 100_000), confidence=detection.confidence,
                        label=detection.label, box=detection.box)
            if track.samples == 2 or (track.moved and not track.motion_reported):
                stage = "moving" if track.moved else "seen"
                events.append(CameraEvent(kind="object", event_id=f"{track.id}:{stage}", moving=track.moved, **base))
                track.motion_reported = track.moved
            duration = now - track.still_since
            if duration >= OBSTRUCTION_SECONDS and detection.label in OBSTRUCTION_CLASSES and not track.stationary_reported:
                events.append(CameraEvent(kind="stationary", event_id=f"{track.id}:still",
                                          stationary_seconds=round(duration, 1), **base))
                track.stationary_reported = True
            if read_plate and plates and detection.label in VEHICLES and not track.plate_reported:
                x1, y1, x2, y2 = detection.box
                plate_boxes = [p for p in plates if x1 <= center(p.box)[0] <= x2 and y1 <= center(p.box)[1] <= y2]
                if plate_boxes:
                    plate_candidates.append((track, base, max(plate_boxes, key=lambda p: p.confidence)))
        if plate_candidates:
            # Bound OCR to one crop per sample and give waiting vehicles a turn.
            track, base, plate_box = min(plate_candidates, key=lambda candidate: candidate[0].last_plate_read)
            track.last_plate_read = now
            plate = read_plate(plate_box.box)
            if plate:
                track.plate_hits.append(plate)
                if track.plate_hits.count(plate) >= 2:
                    sample = {**base, "confidence": min(base["confidence"], plate_box.confidence)}
                    events.append(CameraEvent(kind="plate", event_id=f"{track.id}:plate", plate=plate, **sample))
                    track.plate_reported = True
        return events


class MotionGate:
    """Use a small grayscale preview for motion. Only the active window schedules inference."""

    def __init__(self, cv, quiet_seconds: float, motion_fraction: float):
        self.cv, self.quiet_seconds, self.motion_fraction = cv, quiet_seconds, motion_fraction
        self.previous = None
        self.until = float("-inf")
        self.next_detection = 0.0

    def step(self, frame, now: float) -> tuple[bool, bool]:
        cv = self.cv
        gray = cv.cvtColor(cv.resize(frame, (160, 90), interpolation=cv.INTER_AREA), cv.COLOR_BGR2GRAY)
        gray = cv.GaussianBlur(gray, (5, 5), 0)
        if self.previous is not None:
            difference = cv.absdiff(self.previous, gray)
            changed = cv.countNonZero(cv.threshold(difference, 25, 255, cv.THRESH_BINARY)[1])
            if changed >= difference.size * self.motion_fraction:
                self.until = now + self.quiet_seconds
        self.previous = gray
        active = now <= self.until
        due = active and now + 1e-6 >= self.next_detection
        if due:
            self.next_detection = now + DETECT_INTERVAL
        return active, due


class YoloDetector:
    """CPU inference for a YOLOv8/11 detect ONNX export with raw output and no embedded NMS."""

    def __init__(self, cv, model: Path, labels: list[str], size: int):
        self.cv, self.labels, self.size = cv, labels, size
        try:
            self.net = cv.dnn.readNetFromONNX(str(model))
        except cv.error:
            raise ValueError(f"Could not load ONNX model {model.name}.") from None

    def __call__(self, frame) -> list[Detection]:
        import numpy as np

        cv, size = self.cv, self.size
        height, width = frame.shape[:2]
        scale = size / max(width, height)
        w, h = max(1, round(width * scale)), max(1, round(height * scale))
        xpad, ypad = (size - w) // 2, (size - h) // 2
        image = np.full((size, size, 3), 114, dtype=np.uint8)
        image[ypad:ypad + h, xpad:xpad + w] = cv.resize(frame, (w, h))
        self.net.setInput(cv.dnn.blobFromImage(image, 1 / 255, swapRB=True))
        prediction = self.net.forward()
        if prediction.ndim != 3 or prediction.shape[0:2] != (1, 4 + len(self.labels)):
            raise RuntimeError("Expected raw YOLOv8/11 detect output. Check the ONNX export and class labels.")
        candidates = prediction[0].T
        classes = candidates[:, 4:].argmax(axis=1)
        scores = candidates[np.arange(len(candidates)), 4 + classes]
        boxes, confidences, class_ids = [], [], []
        for i in np.flatnonzero(scores >= 0.5):
            x, y, bw, bh = candidates[i, :4]
            x1 = float(np.clip((x - bw / 2 - xpad) / w, 0, 1))
            y1 = float(np.clip((y - bh / 2 - ypad) / h, 0, 1))
            x2 = float(np.clip((x + bw / 2 - xpad) / w, 0, 1))
            y2 = float(np.clip((y + bh / 2 - ypad) / h, 0, 1))
            if x2 > x1 and y2 > y1:
                boxes.append([x1, y1, x2 - x1, y2 - y1])
                confidences.append(float(scores[i]))
                class_ids.append(int(classes[i]))
        if not boxes:
            return []
        selected = cv.dnn.NMSBoxesBatched(boxes, confidences, class_ids, 0.5, 0.45, top_k=300)
        return [Detection(self.labels[class_ids[i]], confidences[i],
                          (boxes[i][0], boxes[i][1], min(1.0, boxes[i][0] + boxes[i][2]),
                           min(1.0, boxes[i][1] + boxes[i][3]))) for i in selected]


def read_plate(cv, executable: str, frame, box: Box) -> str | None:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = (round(box[0] * w), round(box[1] * h), round(box[2] * w), round(box[3] * h))
    crop = frame[y1:y2, x1:x2]
    if crop.shape[0] < 12 or crop.shape[1] < 40:
        return None
    gray = cv.cvtColor(crop, cv.COLOR_BGR2GRAY)
    gray = cv.resize(gray, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)
    ok, image = cv.imencode(".png", gray)
    if not ok:
        return None
    try:
        result = subprocess.run([executable, "stdin", "stdout", "--psm", "7", "-c",
                                 "tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"],
                                input=image.tobytes(), capture_output=True, timeout=0.45, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    value = re.sub(r"[^A-Z0-9]", "", result.stdout.decode("ascii", errors="ignore").upper())
    return value if 4 <= len(value) <= 12 and any(c.isdigit() for c in value) and any(c.isalpha() for c in value) else None


class LatestStream:
    """Drain a live camera without accumulating a backlog while inference is busy."""

    def __init__(self, cv, source: str):
        self.cv, self.source = cv, source
        self.stop = threading.Event()
        self.latest = None
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self) -> None:
        cv = self.cv
        while not self.stop.is_set():
            capture = cv.VideoCapture(self.source, cv.CAP_FFMPEG, [
                cv.CAP_PROP_OPEN_TIMEOUT_MSEC, 3000, cv.CAP_PROP_READ_TIMEOUT_MSEC, 3000,
            ])
            try:
                while not self.stop.is_set():
                    ok, frame = capture.read()
                    if not ok:
                        break
                    self.latest = (time.monotonic(), datetime.now(UTC), frame)
            finally:
                capture.release()
                self.latest = None
            if not self.stop.is_set():
                LOG.warning("Camera stream disconnected. Retrying.")
                self.stop.wait(2)

    def close(self) -> None:
        self.stop.set()


def file_frames(cv, source: str):
    cap = cv.VideoCapture(source)
    if not cap.isOpened():
        raise ValueError("Could not open the replay video.")
    fps = cap.get(cv.CAP_PROP_FPS)
    if not fps > 0:
        cap.release()
        raise ValueError("Replay video has no usable frame rate.")
    start = datetime.now(UTC)
    frame_number, next_preview = 0, 0.0
    try:
        while cap.grab():
            now = frame_number / fps
            frame_number += 1
            if now + 1e-6 >= next_preview:
                ok, frame = cap.retrieve()
                if ok:
                    yield now, start + timedelta(seconds=now), frame
                next_preview += PREVIEW_INTERVAL
                if next_preview <= now:
                    next_preview = now + PREVIEW_INTERVAL
    finally:
        cap.release()


class EventSender:
    """Keep network retries off the frame loop. Memory use stays bounded during outages."""

    def __init__(self, url: str, token: str):
        self.url, self.token = url, token
        self.pending: queue.Queue[CameraEvent | None] = queue.Queue(maxsize=32)
        self.failed = 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        import httpx

        with httpx.Client(timeout=5, headers={"Authorization": f"Bearer {self.token}"}, trust_env=False) as client:
            while (event := self.pending.get()) is not None:
                for attempt in range(3):
                    try:
                        response = client.post(self.url, json=event.model_dump(mode="json", exclude_none=True))
                        if response.is_success and response.json()["result"]["capture"]["status"] == "processed":
                            break
                        if response.status_code in {400, 401, 403, 404, 413, 422}:
                            self.failed += 1
                            LOG.error("Backend rejected camera event %s (HTTP %s).", event.event_id, response.status_code)
                            break
                    except (httpx.HTTPError, ValueError, KeyError):
                        pass
                    if attempt < 2:
                        time.sleep(0.25 * (attempt + 1))
                else:
                    self.failed += 1
                    LOG.error("Could not deliver camera event %s.", event.event_id)

    def send(self, event: CameraEvent) -> None:
        try:
            self.pending.put_nowait(event)
        except queue.Full:
            self.failed += 1
            LOG.error("Camera queue full. Dropped event %s.", event.event_id)

    def close(self) -> None:
        self.pending.put(None)
        self.thread.join()


def configure_camera_cli(commands) -> None:
    parser = commands.add_parser("camera", help="Send motion-triggered camera observations to the backend")
    parser.add_argument("--project", default="alpha-l3")
    parser.add_argument("--camera-id", required=True)
    parser.add_argument("--zone", required=True, help="Zone code covered by the fixed camera")
    parser.add_argument("--replay", type=Path, help="Replay a local video instead of the preview stream")
    parser.add_argument("--server", default="http://127.0.0.1:8000")
    parser.add_argument("--model", type=Path, required=True, help="YOLOv8/11 raw detection ONNX")
    parser.add_argument("--labels", type=Path, help="One class per line, in model order. Defaults to COCO.")
    parser.add_argument("--size", type=int, default=320, help="Square input size used when exporting the model")
    parser.add_argument("--plate-model", type=Path, help="Optional single-class license-plate detection ONNX")
    parser.add_argument("--plate-size", type=int, default=320)
    parser.add_argument("--quiet-seconds", type=float, default=12)
    parser.add_argument("--motion-fraction", type=float, default=0.008, help="Fraction of changed preview pixels")


def run_camera(args) -> None:
    from .config import get_settings

    try:
        import cv2 as cv
    except ImportError:
        raise ValueError("Install the camera extra with uv sync --locked --extra camera.") from None
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    token = get_settings().camera_token
    preview_url = os.environ.get("AMBER_CAMERA_PREVIEW", "")
    active_url = os.environ.get("AMBER_CAMERA_ACTIVE_STREAM", "")
    server = urlsplit(args.server)
    if not token or (not args.replay and not preview_url):
        raise ValueError("Set AMBER_CAMERA_TOKEN and use --replay or set AMBER_CAMERA_PREVIEW.")
    if server.username or server.password or not (
        server.scheme == "https" and server.hostname
        or server.scheme == "http" and server.hostname in {"127.0.0.1", "::1", "localhost"}
    ):
        raise ValueError("Use HTTPS for remote backends or HTTP on loopback.")
    if not 0 < args.motion_fraction < 1 or not 1 <= args.quiet_seconds <= 120:
        raise ValueError("Motion fraction must be between 0 and 1 and quiet seconds between 1 and 120.")
    if args.size < 32 or args.plate_size < 32:
        raise ValueError("Model input sizes must be at least 32 pixels.")
    # Check IDs before opening a camera or starting the sender.
    CameraEvent(event_id="test", camera_id=args.camera_id, zone_code=args.zone, kind="people",
                observed_at=datetime.now(UTC), confidence=1, samples=2, count=1)
    try:
        labels = [value.strip().lower() for value in args.labels.read_text(encoding="utf-8-sig").splitlines()
                  if value.strip()] if args.labels else COCO
    except OSError:
        raise ValueError("Could not read the model class labels.") from None
    if not labels or any(not re.fullmatch(r"[a-z][a-z0-9 _-]{0,47}", label) for label in labels):
        raise ValueError("Invalid model class labels.")
    labels = ["person" if label in {"people", "pedestrian", "worker"} else label for label in labels]
    detect = YoloDetector(cv, args.model, labels, args.size)
    plates = YoloDetector(cv, args.plate_model, [PLATE_LABEL], args.plate_size) if args.plate_model else None
    ocr = shutil.which("tesseract")
    if (plates or PLATE_LABEL in labels) and not ocr:
        raise ValueError("Install Tesseract on PATH to read license plates.")
    cv.setNumThreads(2)
    gate = MotionGate(cv, args.quiet_seconds, args.motion_fraction)
    url = f"{args.server.rstrip('/')}/api/projects/{quote(args.project, safe='')}/camera-events"
    sender = EventSender(url, token)
    preview = None if args.replay else LatestStream(cv, preview_url)
    main_stream = None
    session = None
    last_main = None
    LOG.info("Camera %s waiting for motion in zone %s.", args.camera_id, args.zone)

    def live_frames():
        last = float("-inf")
        last_idle = float("-inf")
        while True:
            item = preview.latest
            now = time.monotonic()
            if item is not None and now - item[0] <= 2 and item[0] - last >= PREVIEW_INTERVAL:
                last = item[0]
                yield item
            elif (item is None or now - item[0] > 2) and now - last_idle >= PREVIEW_INTERVAL:
                last_idle = now
                yield now, datetime.now(UTC), None
            else:
                time.sleep(0.04)

    try:
        frames = file_frames(cv, str(args.replay)) if args.replay else live_frames()
        for now, observed_at, frame in frames:
            if frame is None:
                gate.previous = None
                gate.until = float("-inf")
                active, due = False, False
            else:
                active, due = gate.step(frame, now)
            if not active:
                if session is not None:
                    LOG.info("Camera %s idle. Inference stopped.", args.camera_id)
                session = None
                if main_stream:
                    main_stream.close()
                    main_stream = None
                continue
            if session is None:
                session = MotionSession(args.camera_id, args.zone)
                LOG.info("Camera %s active. Sampling at up to 2 fps.", args.camera_id)
                if active_url and not args.replay:
                    main_stream = LatestStream(cv, active_url)
                    last_main = None
            if not due:
                continue
            if main_stream:
                main = main_stream.latest
                if main is None or main[0] == last_main or time.monotonic() - main[0] > 2:
                    continue
                last_main, observed_at, frame = main
            detections = detect(frame)
            if plates and any(d.label in VEHICLES for d in detections):
                detections.extend(plates(frame))
            reader = (lambda box: read_plate(cv, ocr, frame, box)) if ocr else None
            for event in session.update(detections, now, observed_at, reader):
                sender.send(event)
    finally:
        if preview:
            preview.close()
        if main_stream:
            main_stream.close()
        sender.close()
    if sender.failed:
        raise RuntimeError(f"{sender.failed} camera events could not be delivered.")
