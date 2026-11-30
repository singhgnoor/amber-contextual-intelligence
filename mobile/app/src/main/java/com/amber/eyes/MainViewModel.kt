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
)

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

    // recording
    var recordingSince by mutableStateOf<Long?>(null)
        private set
    private var recorder: MediaRecorder? = null
    private var recordFile: File? = null

    init {
        restoreDrafts()
        if (base != null) loadZones()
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
                prefs.edit().putString("base", addr.base).putString("project", proj).apply()
                if (proj != project || zs.none { it.code == zoneCode }) setZone("")
                project = proj
                base = addr.base
                zones.clear(); zones.addAll(zs)
                zonesError = null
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
        zoneCode = code
        prefs.edit().putString("zone", code).apply()
    }

    // ---- photo -------------------------------------------------------------------------------------------------

    /** A new empty file for the camera app to write into. */
    fun newPhotoFile(): File = File(dir, "photo-${stamp()}.jpg")

    fun photoTaken(file: File, ok: Boolean) {
        if (ok && file.length() > 0) {
            drafts.add(Draft(id = idFor(file), kind = Kind.PHOTO, file = file, capturedAt = isoNow()))
        } else {
            file.delete()
        }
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
                        )
                    }
                    drafts.removeAll { it.id == d.id }
                    d.file?.delete()
                    sent.add(0, Sent(d.kind, clock(), msg))
                    if (sent.size > 30) sent.removeAt(sent.lastIndex)
                } catch (e: Exception) {
                    val msg = (e as? PortalError)?.message ?: "Couldn't send: ${e.message ?: e.javaClass.simpleName}"
                    update(d.id) { it.copy(sending = false, error = msg) }
                }
            }
            sending = false
            if (drafts.any { it.error != null }) notice = "Some items weren't sent. They're kept here; tap Send to try again."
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
                    drafts.add(Draft(idFor(f), Kind.PHOTO, file = f, capturedAt = iso(Date(f.lastModified()))))
                f.name.startsWith("voice-") && f.name.endsWith(".m4a") ->
                    drafts.add(Draft(idFor(f), Kind.AUDIO, file = f, capturedAt = iso(Date(f.lastModified()))))
                else -> f.delete()
            }
        }
    }

    override fun onCleared() {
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
