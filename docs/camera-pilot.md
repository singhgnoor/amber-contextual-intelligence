# Fixed-camera pilot (experimental)

> [!NOTE]
> **Status: experimental, pending a team decision** ([sprint plan, Q7](../guide/sprint-plan-dec2-6.md#8-open-questions)).
> The pilot runs on an edge box next to a fixed camera and sends structured events (never video or frames) to the
> backend. It isn't part of the MCP surface, the eval or the demo. Two points are still open: whether it stays in
> Round 1, and whether licence-plate reading stays at all, since Track 02's rules say we don't track real people.

Everything below is how to run it today. Commands are run in `backend/`.

Run one edge worker per fixed camera. Set a random `AMBER_CAMERA_TOKEN` on the backend and worker and restart
the backend so it enables camera intake. Use HTTPS when the worker is on a different machine. Keep stream
URLs and the token in environment variables or the ignored `backend/.env`, outside Git.

In `backend/`, install the optional OpenCV extra. On Windows, stop a server using the same virtual environment
before the first sync so the installer can update its command launcher. Give the worker a raw **YOLOv8 or YOLO11 detect** ONNX export
with no embedded NMS. For example, export with `yolo export model=yolo11n.pt format=onnx imgsz=320 nms=False opset=12`
in an Ultralytics environment. Use `--size` if the export uses a different input size and `--labels` for
custom classes in model order.

```powershell
uv sync --locked --extra camera
uv run --locked --extra camera amber-site camera --camera-id CAM-01 --zone 303 --model yolo11n.onnx --replay example.mp4
uv run --locked --extra camera amber-site camera --camera-id CAM-01 --zone 303 --model yolo11n.onnx
```

- Replay takes timestamps from the clip's frame rate. For live operation, set `AMBER_CAMERA_PREVIEW` to
  the low-resolution camera stream. The worker checks a grayscale thumbnail up to four times a second.
  Inference runs at up to **2 fps** after motion and sleeps again after 12 quiet seconds. If
  `AMBER_CAMERA_ACTIVE_STREAM` is set, the worker opens that main stream only during the motion window.
  With a single stream, the preview stays connected and supplies frames for inference.
- Repeated detections become structured camera sightings in the dashboard **Feed**. Configure the camera
  so its view covers the specified zone. A person detection contributes only to an anonymous count.
  For plate OCR, install Tesseract and supply `--plate-model` with a matching single-class ONNX detector,
  or include a `license_plate` class in the main model. The backend receives a plate after two matching
  reads, retains a keyed fingerprint, and shows only a masked value. The worker sends events without video or frames.
- Opt in to possible-obstruction checks with `AMBER_CAMERA_OBSTRUCTION_ZONES`. A supported object class held
  stationary for at least 10 seconds can generate a review flag. The sample project routes it to **SITE_MANAGER**
  through the existing outbox. Give custom models the class names `person`, `box`, `crate` or `pallet`
  where appropriate. COCO weights cover people and common vehicles, and a site-specific detector is needed
  for other equipment classes. Camera sightings are evidence. Human-approved changes create Ideal Map versions.

Code: [camera_worker.py](../backend/src/amber_site/camera_worker.py) (the edge worker),
[camera_events.py](../backend/src/amber_site/camera_events.py) (the event schema the backend accepts) and
`POST /api/projects/{id}/camera-events` (bearer token `AMBER_CAMERA_TOKEN`, compared in constant time). Tests:
[test_camera.py](../backend/tests/test_camera.py).
