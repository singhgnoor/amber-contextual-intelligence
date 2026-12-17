package com.amber.eyes

import android.app.Application
import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

enum class Kind(val api: String, val label: String) { PHOTO("photo", "Photo"), AUDIO("audio", "Voice memo"), TEXT("text", "Note") }

/** Something waiting to be sent. Photos and voice memos live as files in filesDir/captures until they are sent,
 *  so they survive the app being closed. [id] is the server's client_capture_id and never changes on retry. */
data class Draft(
    val id: String,
    val kind: Kind,
    val file: File? = null,
    val text: String? = null,
    val seconds: Int = 0,
    val capturedAt: String,
    val sending: Boolean = false,
    val error: String? = null,
    /** Sent with "Send anyway" after the phone refused it twice; the portal stores it marked as unclear. */
    val qualityOverride: Boolean = false,
)

/** A photo the gate refused, waiting for the worker: retake it, drop it, or (after two refusals) send it anyway. */
data class PhotoRefusal(val file: File, val message: String, val canSendAnyway: Boolean)

data class Sent(val kind: Kind, val time: String, val message: String)

class MainViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = app.getSharedPreferences("eyes_of_amber", Context.MODE_PRIVATE)
    private val dir = File(app.filesDir, "captures").apply { mkdirs() }

    // connection
    var base by mutableStateOf(prefs.getString("base", null))
        private set
    var project by mutableStateOf(prefs.getString("project", null) ?: "alpha-l3")
        private set
    var linkInput by mutableStateOf(prefs.getString("base", "") ?: "")

    // Track 02 rule: captures carry a device ID, never a person's name. A random ID is made once per install;
    // a name saved by an older version of the app is deleted.
    val deviceId: String = prefs.getString("device_id", null) ?: ("EOA-" + UUID.randomUUID().toString().take(8).uppercase())
        .also { prefs.edit().putString("device_id", it).remove("worker").apply() }
    var connecting by mutableStateOf(false)
        private set
    var connectError by mutableStateOf<String?>(null)
        private set

    // capture
    val zones = mutableStateListOf<Zone>()
    var zonesError by mutableStateOf<String?>(null)
        private set
    var zoneCode by mutableStateOf(prefs.getString("zone", "") ?: "")
        private set
    var note by mutableStateOf("")
    val drafts = mutableStateListOf<Draft>()
    val sent = mutableStateListOf<Sent>()
    var sending by mutableStateOf(false)
        private set
    var notice by mutableStateOf<String?>(null)

    // photo quality gate (PhotoGate.kt): a photo too blurred, dark or glared to read is refused right away
    var checkingPhoto by mutableStateOf(false)
        private set
    var refusal by mutableStateOf<PhotoRefusal?>(null)
        private set
    private var refusalsInARow = 0

    // notices from the site (Notices.kt)
    private val noticeStore = NoticeStore(app)
    val notices = mutableStateListOf<Notice>().apply { addAll(noticeStore.list()) }
    var noticesError by mutableStateOf<String?>(null)
        private set
    private var polling: Job? = null
    val unseen: Int get() = notices.count { !it.seen }

    // recording
    var recordingSince by mutableStateOf<Long?>(null)
        private set
    private var recorder: MediaRecorder? = null
    private var recordFile: File? = null

    init {
        restoreDrafts()
        NoticeCenter.channels(app)
        if (base != null) {
            loadZones()
            NoticeJob.schedule(app)
        }
    }

    val hostLabel: String get() = base?.substringAfter("://") ?: ""

    fun connect(raw: String = linkInput, scanned: Boolean = false) {
        val addr = PortalLink.parse(raw, requireScheme = scanned)
        if (addr == null) {
            connectError = if (scanned) "That QR code isn't a portal link. Scan the code on the site manager's screen."
            else "That doesn't look like a web link. Example: https://something.trycloudflare.com"
            return
        }
        linkInput = addr.base
        connecting = true
        connectError = null
        viewModelScope.launch {
            try {
                val client = PortalClient(addr.base)
                val (proj, zs) = withContext(Dispatchers.IO) {
                    val serverProject = client.health()
                    val p = addr.project ?: serverProject ?: "alpha-l3"
                    p to client.zones(p)
                }
                if (prefs.getString("notices_for", null) != "${addr.base}|$proj") {
                    noticeStore.clear()  // another portal or project: its notices start fresh
                    notices.clear()
                }
                prefs.edit().putString("base", addr.base).putString("project", proj)
                    .putString("notices_for", "${addr.base}|$proj").apply()
                if (proj != project || zs.none { it.code == zoneCode }) setZone("")
                project = proj
                base = addr.base
                zones.clear(); zones.addAll(zs)
                zonesError = null
                NoticeJob.schedule(getApplication())
                if (polling != null) pollNow()
            } catch (e: PortalError) {
                connectError = e.message
            } catch (e: Exception) {
                connectError = "Couldn't connect: ${e.message ?: e.javaClass.simpleName}"
            } finally {
                connecting = false
            }
        }
    }

    fun disconnect() {
        if (recordingSince != null) stopRecording()
        base = null
        prefs.edit().remove("base").apply()
        connectError = null
        NoticeJob.cancel(getApplication())
    }

    fun loadZones() {
        val b = base ?: return
        viewModelScope.launch {
            try {
                val zs = withContext(Dispatchers.IO) { PortalClient(b).zones(project) }
                zones.clear(); zones.addAll(zs)
                zonesError = null
            } catch (e: Exception) {
                zonesError = e.message ?: "Can't reach the portal."
            }
        }
    }

    fun setZone(code: String) {
        val changed = code != zoneCode
        zoneCode = code
        prefs.edit().putString("zone", code).apply()
        if (changed && base != null) pollNow()  // the new room's holds, straight away
    }

    // ---- notices -----------------------------------------------------------------------------------------------

    /** Asks every 15 s while the app is on screen (MainActivity onStart/onStop); the background job covers the rest. */
    fun setForeground(on: Boolean) {
        polling?.cancel()
        polling = null
        if (!on) return
        polling = viewModelScope.launch {
            while (isActive) {
                syncNotices()
                delay(15_000)
            }
        }
    }

    fun pollNow() {
        viewModelScope.launch { syncNotices() }
    }

    private suspend fun syncNotices() {
        if (base == null) return
        try {
            val list = withContext(Dispatchers.IO) { NoticeSync.run(getApplication()) }
            notices.clear(); notices.addAll(list)
            noticesError = null
        } catch (e: Exception) {
            noticesError = (e as? PortalError)?.message ?: "Couldn't check for notices."
        }
    }

    fun gotIt(n: Notice) {
        val list = noticeStore.markSeen(n.id)
        notices.clear(); notices.addAll(list)
        val b = base ?: return
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { PortalClient(b).seen(n.id, deviceId) }
            } catch (e: Exception) {
                // seen on this phone; the dashboard's count catches up the next time it is tapped
            }
        }
    }

    // ---- photo -------------------------------------------------------------------------------------------------

    /** A new empty file for the camera app to write into. */
    fun newPhotoFile(): File = File(dir, "photo-${stamp()}.jpg")

    /** The camera app is done. The photo is checked here, on the phone, before it can be sent. */
    fun photoTaken(file: File, ok: Boolean) {
        if (!ok || file.length() == 0L) {
            file.delete()
            return
        }
        checkingPhoto = true
        viewModelScope.launch {
            val verdict = withContext(Dispatchers.IO) { PhotoGate.assess(file) }
            checkingPhoto = false
            if (verdict.ok) {
                refusalsInARow = 0
                drafts.add(Draft(id = idFor(file), kind = Kind.PHOTO, file = file, capturedAt = isoNow()))
            } else {
                refusalsInARow++
                // renamed so it isn't restored as a draft if the app is closed now
                val held = File(dir, "refused-${file.name}").takeIf { file.renameTo(it) } ?: file
                refusal = PhotoRefusal(held, verdict.message, canSendAnyway = refusalsInARow >= 2)
            }
        }
    }

    /** Retake or Cancel: the refused photo is deleted. Cancel also starts the count of refusals again. */
    fun dropRefused(retaking: Boolean) {
        refusal?.file?.delete()
        refusal = null
        if (!retaking) refusalsInARow = 0
    }

    /** After two refusals in a row the worker may send it anyway; the portal stores it marked as unclear. */
    fun sendRefusedAnyway() {
        val r = refusal ?: return
        refusal = null
        refusalsInARow = 0
        val file = File(dir, r.file.name.removePrefix("refused-").removeSuffix(".jpg") + "-anyway.jpg")
        val kept = if (r.file.renameTo(file)) file else r.file
        drafts.add(Draft(id = idFor(kept), kind = Kind.PHOTO, file = kept, capturedAt = isoNow(), qualityOverride = true))
    }

    // ---- voice -------------------------------------------------------------------------------------------------

    fun startRecording() {
        if (recordingSince != null) return
        val file = File(dir, "voice-${stamp()}.m4a")
        val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(getApplication()) else @Suppress("DEPRECATION") MediaRecorder()
        try {
            r.setAudioSource(MediaRecorder.AudioSource.MIC)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            r.setAudioChannels(1)
            r.setAudioSamplingRate(44_100)
            r.setAudioEncodingBitRate(64_000)
            r.setOutputFile(file.absolutePath)
            r.prepare()
            r.start()
        } catch (e: Exception) {
            r.release()
            file.delete()
            notice = "Couldn't start the microphone: ${e.message ?: "unknown error"}"
            return
        }
        recorder = r
        recordFile = file
        recordingSince = SystemClock.elapsedRealtime()
    }

    fun stopRecording() {
        val r = recorder ?: return
        val file = recordFile
        val since = recordingSince ?: SystemClock.elapsedRealtime()
        val seconds = ((SystemClock.elapsedRealtime() - since) / 1000).toInt()
        var ok = true
        try { r.stop() } catch (e: RuntimeException) { ok = false } // stop() throws when nothing was recorded
        r.release()
        recorder = null
        recordFile = null
        recordingSince = null
        if (file == null) return
        if (!ok || seconds < 1 || file.length() == 0L) {
            file.delete()
            notice = "Too short. Hold on a little longer before stopping."
            return
        }
        drafts.add(Draft(id = idFor(file), kind = Kind.AUDIO, file = file, seconds = seconds, capturedAt = isoNow()))
    }

    fun remove(d: Draft) {
        if (d.sending) return
        drafts.removeAll { it.id == d.id }
        d.file?.delete()
    }

    // ---- send --------------------------------------------------------------------------------------------------

    val canSend: Boolean get() = !sending && recordingSince == null && (drafts.isNotEmpty() || note.isNotBlank())

    fun sendAll() {
        val b = base ?: return
        if (!canSend) return
        if (note.isNotBlank()) {
            drafts.add(Draft(id = "eoa-note-${stamp()}", kind = Kind.TEXT, text = note.trim(), capturedAt = isoNow()))
            note = ""
        }
        sending = true
        notice = null
        viewModelScope.launch {
            val client = PortalClient(b)
            for (d in drafts.toList()) {
                update(d.id) { it.copy(sending = true, error = null) }
                try {
                    val msg = withContext(Dispatchers.IO) {
                        client.upload(
                            project = project, kind = d.kind.api, clientId = d.id, deviceId = deviceId,
                            capturedAt = d.capturedAt, zoneCode = zoneCode.ifBlank { null }, text = d.text,
                            file = d.file, mime = when (d.kind) { Kind.PHOTO -> "image/jpeg"; Kind.AUDIO -> "audio/mp4"; else -> null },
                            qualityOverride = d.qualityOverride,
                        )
                    }
                    drafts.removeAll { it.id == d.id }
                    d.file?.delete()
                    sent.add(0, Sent(d.kind, clock(), msg))
                    if (sent.size > 30) sent.removeAt(sent.lastIndex)
                } catch (e: RetakeRequired) {
                    // the portal can't read it either: sending it again won't help, so it isn't kept
                    drafts.removeAll { it.id == d.id }
                    d.file?.delete()
                    notice = "${e.message} Take the photo again."
                } catch (e: Exception) {
                    val msg = (e as? PortalError)?.message ?: "Couldn't send: ${e.message ?: e.javaClass.simpleName}"
                    update(d.id) { it.copy(sending = false, error = msg) }
                }
            }
            sending = false
            if (drafts.any { it.error != null }) notice = "Some items weren't sent. They're kept here; tap Send to try again."
            syncNotices()  // what was just sent may already have an answer (a retake, a hold)
        }
    }

    private fun update(id: String, f: (Draft) -> Draft) {
        val i = drafts.indexOfFirst { it.id == id }
        if (i >= 0) drafts[i] = f(drafts[i])
    }

    /** Photos and voice memos not sent before the app was closed come back as drafts. */
    private fun restoreDrafts() {
        dir.listFiles()?.sortedBy { it.lastModified() }?.forEach { f ->
            when {
                f.length() == 0L -> f.delete()
                f.name.startsWith("photo-") && f.name.endsWith(".jpg") ->
                    drafts.add(Draft(idFor(f), Kind.PHOTO, file = f, capturedAt = iso(Date(f.lastModified())),
                        qualityOverride = f.name.endsWith("-anyway.jpg")))
                f.name.startsWith("voice-") && f.name.endsWith(".m4a") ->
                    drafts.add(Draft(idFor(f), Kind.AUDIO, file = f, capturedAt = iso(Date(f.lastModified()))))
                else -> f.delete()
            }
        }
    }

    override fun onCleared() {
        polling?.cancel()
        refusal?.file?.delete()
        if (recordingSince != null) stopRecording()
        super.onCleared()
    }

    private fun idFor(f: File) = "eoa-" + f.nameWithoutExtension
    private fun stamp() = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date()) + "-" +
        UUID.randomUUID().toString().take(6)
    private fun isoNow() = iso(Date())
    private fun iso(d: Date) = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US).format(d)
    private fun clock() = android.text.format.DateFormat.getTimeFormat(getApplication()).format(Date()) // follows the phone's 12/24 h setting
}
