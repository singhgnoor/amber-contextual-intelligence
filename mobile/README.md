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
- **Permissions:** the app asks for the microphone, and only when you first record. It has no camera
  permission: it uses Google's code scanner and the camera app instead.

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
| `MainActivity.kt` | The two screens (Connect, Capture), theme with the dashboard's colours, QR scanner |

Versions: AGP 9.5.1, Kotlin 2.4.21 (built into AGP), Compose BOM 2026.09.00, compileSdk/targetSdk 37, minSdk 26.
