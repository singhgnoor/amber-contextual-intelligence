# Eyes of Amber (Android)

A small app for site workers. Scan the portal's QR code once, then send a **photo**, a **voice memo** or a
**note** with the room you're in. Each one goes through the same pipeline as every other capture and shows
up in the site manager's dashboard (**Site log** tab, plus pins and flags on the plan).

```
phone (Eyes of Amber) ──HTTPS──> cloudflared tunnel ──> amber-site serve on the manager's computer
                                                         POST /api/projects/{id}/captures
dashboard (same computer) <── polls /api/projects/{id}/captures every 5 s
```

## On site

1. On the manager's computer:

   ```powershell
   cd backend; uv run amber-site serve
   ```

   ```powershell
   cloudflared tunnel --protocol http2 --url 127.0.0.1:8000
   ```

   Open the dashboard and click **Connect phones**. Paste the `https://….trycloudflare.com` address there
   once, or set `AMBER_PUBLIC_URL` in `backend/.env`. The quick-tunnel address changes every time cloudflared
   restarts, so workers then scan the new QR code.
2. Workers scan that QR code with the phone camera. It opens `<portal>/upload`, which links the app
   (`<portal>/app.apk`) and also works as a web form without the app. To install the APK, the phone has to
   allow its browser to "install unknown apps". Play Protect may warn about it, because it is debug-signed and
   doesn't come from the Play Store.
3. In the app: tap **Scan the portal QR code**, point it at the same QR code. Pick a room, then
   take a photo, record a voice memo or type a note, and tap **Send**.

What the app does:

- **Photos** use the phone's own camera app. The original JPEG is uploaded, and the server strips its GPS, device and
  owner metadata before storing it (the pixels are kept byte for byte). Where it was taken is the room the worker picked.
  If the camera saves HEIC, the server refuses it: set the camera to JPEG ("Most compatible" on an iPhone).
- **Voice memos** are recorded in the app (AAC `.m4a`). The server removes any container tags (such as a location) and
  transcribes them with Whisper.
- **Notes** are plain text.
- **Several items in one Send** go up one by one.
- **Failed sends:** an item that fails stays on the phone with the reason; tap **Send** again to retry. Each
  item keeps its `client_capture_id`, so a retry never makes a duplicate on the server. Photos and voice memos
  that weren't sent are still there after the app is closed. Typed notes are only kept while the app is open.
- **Who sent it:** a random device ID made once per install (`EOA-1A2B3C4D`, shown in the app's header) goes in
  `device_id`, and the Site log tab shows it. The app never asks for a name (Track 02: device IDs, not people).
- **Photos nobody could read are refused on the phone.** The moment the camera app returns, `PhotoGate.kt` measures
  the photo (no model, no network): blurry, glare over the subject, too dark, washed out or too small. A refused photo
  is never sent; the app says what to fix ("Hold the phone still, tap the screen on the label to focus") with a
  **Retake** button. After two refusals in a row it also offers **Send anyway**: the portal stores that photo marked
  `photo_quality.override`, so a wrong refusal is never a dead end. The portal runs the same checks on upload
  (`backend/src/amber_site/photo_quality.py`, same thresholds), so the web form and older app versions are covered,
  and it answers 422 `retake: true`. Thresholds are set where a nameplate stops being readable by eye: a borderline
  photo still goes to the model's reading, and if that can't read the text the phone gets a **Retake** notice.
- **Notices from the site.** The phone is told when a person approves or rejects something it reported, when work
  must hold in the room it's in (a critical problem there: wrong unit, spec breach, drill strike risk...), when a
  photo it sent couldn't be read, and when the site manager writes to its room or to every phone. They appear at
  the top of the app (**From the site**, with **Got it**) and as Android notifications: holds and urgent messages on
  a high-priority channel. The app checks every 15 s while it's open and about every 15 minutes in the background
  (a JobScheduler job, Android's shortest period). There is no push service: the portal is a laptop behind a quick
  tunnel. The phone sends its device ID and the room picked; the portal uses the room for that answer only and
  doesn't store it. **Battery Saver blocks background network**, so on a phone with it on, notices arrive when the
  app is next opened.
- **Permissions:** the app asks for the microphone, and only when you first record, and (Android 13+) once for
  notifications. It has no camera permission: it uses Google's code scanner and the camera app instead.

## Build and install

You need Android Studio, or its SDK plus its bundled JDK.

```powershell
cd mobile; $env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"; .\gradlew shareApk
```

`shareApk` builds the debug APK and copies it to `mobile/dist/eyes-of-amber.apk`. The portal serves it at
`/app.apk` from there (the `AMBER_APK_PATH` setting changes where it looks). The APK is debug-signed and meant
for sideloading. Never commit it.

Install it on a phone connected over USB with debugging on:

```powershell
cd mobile; .\gradlew installDebug
```

To test against a portal on this computer without a tunnel:

```powershell
adb reverse tcp:8000 tcp:8000
```

Then type `localhost:8000` as the portal link in the app.

## Code

| File | What it does |
|---|---|
| `Portal.kt` | Link parsing (keeps scheme, host, port and `?project=`), `/api/health`, rooms from `/map`, multipart upload, readable errors |
| `MainViewModel.kt` | Connection, room, drafts (photo / voice / note), recorder, sending and retry |
| `MainActivity.kt` | The two screens (Connect, Capture), theme with the dashboard's colours, QR scanner, the refused-photo dialog, notice cards |
| `PhotoGate.kt` | The photo quality gate on the phone (same checks as the portal's `photo_quality.py`); unit test `src/test/.../PhotoGateTest.kt` |
| `Notices.kt` | Notices from the site: notification channels, the local list, the sync, the background job |

Unit tests (the photo gate on the sample photos, glare, dark, tiny and blank frames):

```powershell
cd mobile; .\gradlew testDebugUnitTest
```

Versions: AGP 9.5.1, Kotlin 2.4.21 (built into AGP), Compose BOM 2026.09.00, compileSdk/targetSdk 37, minSdk 26.
