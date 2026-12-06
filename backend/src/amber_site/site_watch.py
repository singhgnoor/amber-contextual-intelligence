"""Site watch edge worker: many fixed CCTV streams in, a few keyframes out.

Each camera in projects/<id>/cameras.yaml gets one thread: the bundled ffmpeg decodes its stream (RTSP, HTTP or a
file) at a low frame rate into 960x540 RGB frames, and a KeyframeGate decides which few frames are worth reading:

  scene change  enough of the view differs from the last keyframe sent (share of 64x36 grey-thumbnail cells that
                changed by more than CELL_DELTA levels: a pallet in a corridor is ~5 %, sensor noise ~0) and the view
                has then settled (frame-to-frame motion low for a moment); the sharpest settled frame is sent, so a
                model never reads a frame blurred by movement
  heartbeat     a frame at least every heartbeat_seconds, so something that stays still (a pallet in an exit route)
                is seen again and can be confirmed
  spend cap     at most max_keyframes_per_hour per camera; a busy camera can't run up a model bill

Only keyframes leave the edge, as PNG, to POST /api/projects/{id}/scene-frames (bearer AMBER_CAMERA_TOKEN); the
backend reads and checks them (scene.py). Video is never stored or sent. Needs only ffmpeg (bundled with
imageio-ffmpeg) and numpy, no OpenCV.
"""

from __future__ import annotations

import logging
import queue
import struct
import subprocess
import threading
import time
import zlib
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

import numpy as np

from .scene import CameraSpec, load_cameras

LOG = logging.getLogger("amber_site.site_watch")
WIDTH, HEIGHT = 960, 540  # every stream is scaled and padded to this, so thumbnails are exact block means
THUMB = (36, 64)  # 15 x 15 pixel blocks
CELL_DELTA = 18.0  # grey levels a thumbnail cell must move by to count as changed


# ------------------------------------------------------------------ frames

def grey(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def block_mean(img: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    h, w = shape
    return img.reshape(h, img.shape[0] // h, w, img.shape[1] // w).mean(axis=(1, 3))


def sharpness(g: np.ndarray) -> float:
    """Variance of the Laplacian of the full-resolution grey frame: high for crisp edges (a readable tag), low for
    motion blur. Full resolution on purpose: the fine edges that make a tag readable vanish in a thumbnail."""
    lap = -4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    return float(lap.var())


def changed(a: np.ndarray, b: np.ndarray) -> float:
    """Share of thumbnail cells (0-1) whose grey level moved by more than CELL_DELTA."""
    return float((np.abs(a - b) > CELL_DELTA).mean())


def png_bytes(rgb: np.ndarray) -> bytes:
    """A deterministic PNG (same pixels, same bytes, on every platform), so a recorded model reading replays."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def ffmpeg_frames(source: str, fps: float = 2.0, realtime: bool = False,
                  stop: threading.Event | None = None) -> Iterator[tuple[float, np.ndarray]]:
    """(seconds into the stream, 960x540 RGB frame). Ends when the stream ends or `stop` is set."""
    cmd = [_ffmpeg(), "-nostdin", "-loglevel", "error"]
    if source.startswith("rtsp://"):
        cmd += ["-rtsp_transport", "tcp"]
    if realtime:
        cmd += ["-re"]
    cmd += ["-i", source, "-an", "-vf",
            f"fps={fps},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # drain ffmpeg's messages on a thread (a live stream's decode warnings would otherwise fill the pipe and stall it);
    # keep the last few for the log
    errors: deque[str] = deque(maxlen=5)
    drain = threading.Thread(target=lambda: errors.extend(ln.decode("utf-8", "replace").strip() for ln in proc.stderr),
                             daemon=True)
    drain.start()
    size, n = WIDTH * HEIGHT * 3, 0
    try:
        while not (stop and stop.is_set()):
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield n / fps, np.frombuffer(buf, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)
            n += 1
    finally:
        proc.kill()
        proc.wait()
        drain.join(1)
        if n == 0:
            LOG.warning("No frames from %s%s", _safe(source), f": {errors[-1]}" if errors else "")


def _safe(source: str) -> str:
    """A stream URL for logs, without credentials."""
    parts = urlsplit(source)
    return f"{parts.scheme}://{parts.hostname}{parts.path}" if parts.scheme and parts.hostname else Path(source).name


# ------------------------------------------------------------------ keyframe choice

@dataclass
class Keyframe:
    t: float
    frame: np.ndarray
    reason: str  # baseline | scene_change | heartbeat
    change: float  # share of the view (0-1) that differs from the last keyframe
    sharpness: float


class KeyframeGate:
    """Event-driven frame selection: read a frame when the scene has changed and settled, else on a slow heartbeat."""

    def __init__(self, change: float = 0.02, settle: float = 0.005, settle_seconds: float = 1.5, max_wait: float = 20.0,
                 heartbeat: float = 300.0, max_per_hour: int = 60):
        self.change, self.settle, self.settle_seconds, self.max_wait = change, settle, settle_seconds, max_wait
        self.heartbeat, self.max_per_hour = heartbeat, max_per_hour
        self.key_thumb: np.ndarray | None = None
        self.prev: np.ndarray | None = None
        self.pending_since: float | None = None
        self.quiet_since: float | None = None
        self.best: tuple[float, np.ndarray, np.ndarray, float] | None = None  # t, frame, thumb, sharpness
        self.last_emit = float("-inf")
        self.emitted: deque[float] = deque()
        self.suppressed = 0
        self.frames = 0

    def step(self, t: float, frame: np.ndarray) -> Keyframe | None:
        self.frames += 1
        g = grey(frame.astype(np.float32))
        thumb = block_mean(g, THUMB)
        motion = changed(thumb, self.prev) if self.prev is not None else 0.0
        self.prev = thumb
        diff = changed(thumb, self.key_thumb) if self.key_thumb is not None else float("inf")
        if self.pending_since is None and diff >= self.change:
            self.pending_since, self.quiet_since, self.best = t, None, None
        if self.pending_since is not None:
            if motion < self.settle:
                self.quiet_since = t if self.quiet_since is None else self.quiet_since
                s = sharpness(g)
                if self.best is None or s > self.best[3]:
                    self.best = (t, frame, thumb, s)
            else:
                self.quiet_since = None
            settled = self.quiet_since is not None and t - self.quiet_since >= self.settle_seconds
            if settled or t - self.pending_since >= self.max_wait:
                bt, bf, bthumb, bs = self.best or (t, frame, thumb, sharpness(g))
                reason = "baseline" if self.key_thumb is None else "scene_change"
                change = 0.0 if self.key_thumb is None else changed(bthumb, self.key_thumb)
                self.pending_since, self.best = None, None
                return self._emit(Keyframe(bt, bf, reason, round(change, 3), round(bs, 1)), bthumb, t)
            return None
        if t - self.last_emit >= self.heartbeat:
            return self._emit(Keyframe(t, frame, "heartbeat", round(diff, 3), round(sharpness(g), 1)), thumb, t)
        return None

    def _emit(self, kf: Keyframe, thumb: np.ndarray, now: float) -> Keyframe | None:
        while self.emitted and now - self.emitted[0] > 3600:
            self.emitted.popleft()
        self.last_emit = now
        if len(self.emitted) >= self.max_per_hour:
            self.suppressed += 1
            return None
        self.emitted.append(now)
        self.key_thumb = thumb
        return kf


# ------------------------------------------------------------------ sending

class FrameSender:
    """POST keyframes off the frame loop; memory stays bounded during a network outage."""

    def __init__(self, server: str, project: str, token: str):
        self.url = f"{server.rstrip('/')}/api/projects/{quote(project, safe='')}/scene-frames"
        self.token = token
        self.pending: queue.Queue = queue.Queue(maxsize=16)
        self.sent = self.failed = 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        import httpx
        with httpx.Client(timeout=120, headers={"Authorization": f"Bearer {self.token}"}, trust_env=False) as client:
            while (item := self.pending.get()) is not None:
                camera_id, kf, observed_at = item
                data = {"camera_id": camera_id, "observed_at": observed_at, "reason": kf.reason, "stream_t": f"{kf.t:.2f}",
                        "change": str(kf.change), "sharpness": str(kf.sharpness)}
                for attempt in range(3):
                    try:
                        r = client.post(self.url, data=data, files={"file": (f"{camera_id}.png", png_bytes(kf.frame), "image/png")})
                        if r.is_success:
                            res = r.json()["result"]
                            self.sent += 1
                            LOG.info("%s %s keyframe at %.1f s: %s; flags: %s", camera_id, kf.reason, kf.t,
                                     res["capture"]["status"], ", ".join(f["code"] for f in res["flags"]) or "none")
                            break
                        if r.status_code in {400, 401, 403, 404, 413, 415, 422, 503}:
                            self.failed += 1
                            LOG.error("Backend refused %s keyframe (HTTP %s): %s", camera_id, r.status_code, r.text[:200])
                            break
                    except (httpx.HTTPError, ValueError, KeyError):
                        pass
                    if attempt < 2:
                        time.sleep(1.0 * (attempt + 1))
                else:
                    self.failed += 1
                    LOG.error("Could not deliver a %s keyframe.", camera_id)

    def send(self, camera_id: str, kf: Keyframe, observed_at: str) -> None:
        try:
            self.pending.put_nowait((camera_id, kf, observed_at))
        except queue.Full:
            self.failed += 1
            LOG.error("Keyframe queue full; dropped a %s keyframe.", camera_id)

    def close(self) -> None:
        self.pending.put(None)
        self.thread.join()


def watch_camera(cam: CameraSpec, source: str, sender: FrameSender, fps: float, live: bool, realtime: bool,
                 start: datetime, stop: threading.Event) -> None:
    gate = KeyframeGate(heartbeat=cam.heartbeat_seconds, max_per_hour=cam.max_keyframes_per_hour)
    t0 = time.monotonic()
    while not stop.is_set():
        # one clock across reconnects: a live stream's own time restarts at 0, the gate's heartbeat and cap must not
        offset = time.monotonic() - t0 if live else 0.0
        for t, frame in ffmpeg_frames(source, fps, realtime, stop):
            kf = gate.step(offset + t, frame)
            if kf:
                at = datetime.now(UTC) if live else start + timedelta(seconds=kf.t)
                sender.send(cam.camera_id, kf, at.isoformat(timespec="seconds"))
        if not live:
            break
        LOG.warning("%s stream ended; reconnecting in 3 s.", cam.camera_id)
        stop.wait(3)
    LOG.info("%s: %d frames looked at, %d keyframes sent, %d held back by the hourly cap.", cam.camera_id, gate.frames,
             len(gate.emitted), gate.suppressed)


# ------------------------------------------------------------------ CLI

def configure_watch_cli(commands) -> None:
    p = commands.add_parser("watch", help="Watch fixed CCTV streams and send keyframes when a scene changes")
    p.add_argument("--project", default="alpha-l3")
    p.add_argument("--server", default="http://127.0.0.1:8000")
    p.add_argument("--camera", action="append", default=[], metavar="ID",
                   help="Only these cameras from cameras.yaml (repeatable). Default: every camera with a source.")
    p.add_argument("--source", action="append", default=[], metavar="ID=PATH_OR_URL",
                   help="Override a camera's source, e.g. CAM-L3-303=clip.mp4 (repeatable)")
    p.add_argument("--fps", type=float, default=2.0, help="Frames per second looked at (default 2)")
    p.add_argument("--realtime", action="store_true", help="Play files at their own speed instead of as fast as possible")
    p.add_argument("--start", help="Clock time of second 0 of a file (ISO). Default: now")


def run_watch(args) -> None:
    from .config import get_settings
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = get_settings()
    token = settings.camera_token
    if not token:
        raise ValueError("Set AMBER_CAMERA_TOKEN on the backend and here (the same random value).")
    server = urlsplit(args.server)
    if server.username or server.password or not (
            server.scheme == "https" and server.hostname
            or server.scheme == "http" and server.hostname in {"127.0.0.1", "::1", "localhost"}):
        raise ValueError("Use HTTPS for a remote backend, or HTTP on this machine.")
    if not 0.2 <= args.fps <= 10:
        raise ValueError("--fps must be between 0.2 and 10.")
    cams = load_cameras(settings.projects_dir, args.project)
    if not cams:
        raise ValueError(f"No cameras listed in projects/{args.project}/cameras.yaml.")
    overrides = {}
    for item in args.source:
        cid, _, src = item.partition("=")
        if cid not in cams or not src:
            raise ValueError(f"--source {item}: use ID=PATH_OR_URL with a camera from cameras.yaml.")
        overrides[cid] = src
    chosen = [c for c in cams.values() if not args.camera or c.camera_id in args.camera]
    jobs = [(c, overrides.get(c.camera_id) or c.resolved_source()) for c in chosen]
    jobs = [(c, s) for c, s in jobs if s]
    if not jobs:
        raise ValueError("No camera has a source: give --source ID=PATH_OR_URL, or set the env var its source names.")
    start = datetime.fromisoformat(args.start) if args.start else datetime.now(UTC)
    sender = FrameSender(args.server, args.project, token)
    stop = threading.Event()
    threads = []
    for cam, src in jobs:
        live = "://" in src and not src.startswith("file://")
        if not live and not Path(src).exists():
            raise ValueError(f"{cam.camera_id}: no such file {src}")
        LOG.info("%s watching %s (zone %s%s).", cam.camera_id, _safe(src), cam.zone, ", keep clear" if cam.keep_clear else "")
        th = threading.Thread(target=watch_camera, args=(cam, src, sender, args.fps, live, args.realtime, start, stop),
                              daemon=True, name=cam.camera_id)
        th.start()
        threads.append(th)
    try:
        for th in threads:
            while th.is_alive():
                th.join(0.5)
    except KeyboardInterrupt:
        stop.set()
    finally:
        sender.close()
    if sender.failed:
        raise RuntimeError(f"{sender.failed} keyframes could not be delivered.")
