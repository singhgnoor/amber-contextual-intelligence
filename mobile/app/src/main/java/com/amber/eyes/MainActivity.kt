package com.amber.eyes

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.google.android.gms.common.moduleinstall.ModuleInstall
import com.google.android.gms.common.moduleinstall.ModuleInstallRequest
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.io.File

class MainActivity : ComponentActivity() {
    private val vm: MainViewModel by viewModels()

    companion object {
        /** Set on the intent a notification opens, so the app checks for notices at once. */
        const val EXTRA_NOTICE = "com.amber.eyes.NOTICE"
    }

    override fun onStart() {
        super.onStart()
        vm.setForeground(true)  // asks the portal for notices every 15 s while on screen
    }

    override fun onStop() {
        vm.setForeground(false)  // the background job takes over (about every 15 min)
        super.onStop()
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        if (intent.hasExtra(EXTRA_NOTICE)) vm.pollNow()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            AmberTheme {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    Box(
                        Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing),
                        contentAlignment = Alignment.TopCenter,
                    ) {
                        Box(Modifier.widthIn(max = 560.dp).fillMaxSize()) {
                            if (vm.base == null) ConnectScreen(vm, ::scanQr) else CaptureScreen(vm)
                        }
                    }
                }
            }
        }
    }

    /** Google's code scanner: its own camera screen, no camera permission for this app. */
    private fun scanQr(onResult: (String?, String?) -> Unit) {
        val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
        val scanner = GmsBarcodeScanning.getClient(this, options)
        // Make sure the scanner module is on the phone (Play services downloads it once).
        ModuleInstall.getClient(this)
            .installModules(ModuleInstallRequest.newBuilder().addApi(scanner).build())
            .addOnFailureListener { /* startScan below reports a clear error if it really is missing */ }
        scanner.startScan()
            .addOnSuccessListener { onResult(it.rawValue, null) }
            .addOnCanceledListener { onResult(null, null) }
            .addOnFailureListener {
                onResult(null, "The QR scanner isn't ready on this phone (${it.message ?: "Google Play services"}). Type the link instead.")
            }
    }
}

// ---- theme: same colours as the web dashboard (web/src/styles.css) -------------------------------------------------

private val Light: ColorScheme = lightColorScheme(
    primary = Color(0xFFC2571A), onPrimary = Color.White,
    background = Color(0xFFF4F2EE), onBackground = Color(0xFF1F1D1A),
    surface = Color(0xFFFFFFFF), onSurface = Color(0xFF1F1D1A),
    surfaceVariant = Color(0xFFEFECE6), onSurfaceVariant = Color(0xFF6D685F),
    outline = Color(0xFFE2DED6), outlineVariant = Color(0xFFE2DED6),
    secondaryContainer = Color(0xFFEFECE6), onSecondaryContainer = Color(0xFF1F1D1A),
    error = Color(0xFFC0392B), tertiary = Color(0xFF2F7D4F),
)
private val Dark: ColorScheme = darkColorScheme(
    primary = Color(0xFFE0783A), onPrimary = Color.White,
    background = Color(0xFF151412), onBackground = Color(0xFFECEBE7),
    surface = Color(0xFF1E1C1A), onSurface = Color(0xFFECEBE7),
    surfaceVariant = Color(0xFF262421), onSurfaceVariant = Color(0xFFA29D94),
    outline = Color(0xFF33302C), outlineVariant = Color(0xFF33302C),
    secondaryContainer = Color(0xFF262421), onSecondaryContainer = Color(0xFFECEBE7),
    error = Color(0xFFEF6A5A), tertiary = Color(0xFF4FAE75),
)

@Composable
fun AmberTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, content = content)
}

@Composable
private fun BrandMark(size: Int) {
    Box(
        Modifier.size(size.dp).clip(RoundedCornerShape((size * 0.27f).dp)).background(MaterialTheme.colorScheme.primary),
        contentAlignment = Alignment.Center,
    ) {
        Image(painterResource(R.drawable.ic_launcher_foreground), contentDescription = null, modifier = Modifier.size((size * 1.5f).dp))
    }
}

@Composable
private fun Muted(text: String, modifier: Modifier = Modifier, size: Int = 14) {
    Text(text, modifier = modifier, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = size.sp)
}

@Composable
private fun SectionTitle(text: String) {
    Text(
        text.uppercase(), color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp,
        fontWeight = FontWeight.SemiBold, letterSpacing = 0.8.sp, modifier = Modifier.padding(top = 20.dp, bottom = 8.dp),
    )
}

private val cardBorder @Composable get() = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)

// ---- connect ------------------------------------------------------------------------------------------------------

@Composable
private fun ConnectScreen(vm: MainViewModel, scan: ((String?, String?) -> Unit) -> Unit) {
    var scanError by remember { mutableStateOf<String?>(null) }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(horizontal = 20.dp, vertical = 28.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        BrandMark(56)
        Text("Eyes of Amber", fontSize = 28.sp, fontWeight = FontWeight.Bold)
        Muted("Send site photos, voice memos and notes to the site manager.", size = 16)
        Spacer(Modifier.height(8.dp))

        Button(
            onClick = {
                scanError = null
                scan { value, err ->
                    scanError = err
                    if (value != null) vm.connect(value, scanned = true)
                }
            },
            enabled = !vm.connecting, modifier = Modifier.fillMaxWidth().height(56.dp), shape = RoundedCornerShape(10.dp),
        ) { Text("Scan the portal QR code", fontSize = 17.sp, fontWeight = FontWeight.SemiBold) }

        Muted("or type the link", Modifier.align(Alignment.CenterHorizontally))
        OutlinedTextField(
            value = vm.linkInput, onValueChange = { vm.linkInput = it }, singleLine = true,
            label = { Text("Portal link") }, placeholder = { Text("https://….trycloudflare.com") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go),
            keyboardActions = KeyboardActions(onGo = { if (!vm.connecting && vm.linkInput.isNotBlank()) vm.connect() }),
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedButton(
            onClick = { vm.connect() }, enabled = !vm.connecting && vm.linkInput.isNotBlank(),
            modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(10.dp),
        ) {
            if (vm.connecting) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                Spacer(Modifier.size(10.dp))
                Text("Connecting…")
            } else Text("Connect", fontSize = 16.sp)
        }
        (vm.connectError ?: scanError)?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Spacer(Modifier.height(8.dp))
        Muted("The QR code is on the site manager's screen: dashboard → Connect phones.", size = 13)
    }
}

// ---- capture ------------------------------------------------------------------------------------------------------

@Composable
private fun CaptureScreen(vm: MainViewModel) {
    val context = LocalContext.current
    var pendingPhoto by rememberSaveable { mutableStateOf<String?>(null) }
    val takePicture = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        pendingPhoto?.let { vm.photoTaken(File(it), ok) }
        pendingPhoto = null
    }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) vm.startRecording() else vm.notice = "Voice memos need the microphone. Allow it in the phone's settings."
    }
    // Android 13+: notifications need the worker's OK. Asked once, on the first visit to this screen.
    val askNotify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        val prefs = context.getSharedPreferences("eyes_of_amber", Context.MODE_PRIVATE)
        if (Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("asked_notify", false) &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            prefs.edit().putBoolean("asked_notify", true).apply()
            askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
    val takePhoto: () -> Unit = {
        val file = vm.newPhotoFile()
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
        pendingPhoto = file.absolutePath
        try { takePicture.launch(uri) } catch (e: Exception) {
            pendingPhoto = null
            vm.notice = "No camera app found on this phone."
        }
    }

    vm.refusal?.let { r ->
        AlertDialog(
            onDismissRequest = { },  // a choice is needed: the photo is held until then
            title = { Text("Photo not accepted") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(r.message, fontSize = 16.sp)
                    Muted(
                        if (r.canSendAnyway) "Still can't get a clear shot? Send anyway, and the site manager sees it was marked unclear."
                        else "Nobody could read it, so it isn't sent.",
                        size = 13,
                    )
                }
            },
            confirmButton = {
                Button(onClick = { vm.dropRefused(retaking = true); takePhoto() }) { Text("Retake") }
            },
            dismissButton = {
                Row {
                    if (r.canSendAnyway) TextButton(onClick = { vm.sendRefusedAnyway() }) { Text("Send anyway") }
                    TextButton(onClick = { vm.dropRefused(retaking = false) }) { Text("Cancel") }
                }
            },
        )
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(horizontal = 16.dp, vertical = 12.dp),
    ) {
        // header
        Row(verticalAlignment = Alignment.CenterVertically) {
            BrandMark(36)
            Column(Modifier.weight(1f).padding(start = 10.dp)) {
                Text("Eyes of Amber", fontWeight = FontWeight.Bold, fontSize = 18.sp)
                Muted(
                    listOf(vm.hostLabel, vm.deviceId).filter { it.isNotEmpty() }.joinToString(" · "),
                    size = 12,
                )
            }
            TextButton(onClick = { vm.disconnect() }, enabled = !vm.sending) { Text("Change") }
        }
        vm.zonesError?.let {
            Card(
                Modifier.fillMaxWidth().padding(top = 10.dp), border = cardBorder,
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Text(it, color = MaterialTheme.colorScheme.error, fontSize = 14.sp)
                    TextButton(onClick = { vm.loadZones() }) { Text("Try again") }
                }
            }
        }

        if (vm.notices.isNotEmpty()) {
            SectionTitle(if (vm.unseen > 0) "From the site (${vm.unseen} new)" else "From the site")
            NoticeList(vm, onRetake = takePhoto)
        }

        SectionTitle("Where are you?")
        RoomPicker(vm)

        SectionTitle("Capture")
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            BigButton(
                if (vm.checkingPhoto) "Checking photo…" else "Take photo", Modifier.weight(1f),
                enabled = vm.recordingSince == null && !vm.sending && !vm.checkingPhoto && vm.refusal == null,
            ) { takePhoto() }
            val since = vm.recordingSince
            if (since == null) {
                BigButton("Record voice", Modifier.weight(1f), enabled = !vm.sending) {
                    if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                        vm.startRecording()
                    } else askMic.launch(Manifest.permission.RECORD_AUDIO)
                }
            } else {
                var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
                LaunchedEffect(since) { while (true) { now = SystemClock.elapsedRealtime(); delay(250) } }
                BigButton("Stop  ${mmss(((now - since) / 1000).toInt())}", Modifier.weight(1f), danger = true) { vm.stopRecording() }
            }
        }
        OutlinedTextField(
            value = vm.note, onValueChange = { vm.note = it }, minLines = 3,
            label = { Text("Or type a note") },
            placeholder = { Text("e.g. DB-3C moved to the spine corridor because the cable tray clashes") },
            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
            modifier = Modifier.fillMaxWidth().padding(top = 12.dp),
        )

        if (vm.drafts.isNotEmpty()) {
            SectionTitle("Ready to send (${vm.drafts.size})")
            vm.drafts.forEach { DraftRow(it, onRemove = { vm.remove(it) }) }
        }

        vm.notice?.let { Text(it, color = MaterialTheme.colorScheme.error, fontSize = 14.sp, modifier = Modifier.padding(top = 10.dp)) }

        val count = vm.drafts.size + if (vm.note.isNotBlank()) 1 else 0
        Button(
            onClick = { vm.sendAll() }, enabled = vm.canSend,
            modifier = Modifier.fillMaxWidth().padding(top = 16.dp).height(56.dp), shape = RoundedCornerShape(10.dp),
        ) {
            if (vm.sending) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = MaterialTheme.colorScheme.onPrimary)
                Spacer(Modifier.size(10.dp))
                Text("Sending… the portal is reading it", fontSize = 16.sp)
            } else {
                Text(if (count > 1) "Send $count items" else "Send", fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            }
        }

        if (vm.sent.isNotEmpty()) {
            SectionTitle("Sent")
            vm.sent.forEach { s ->
                Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("✓ ${s.kind.label}", fontWeight = FontWeight.SemiBold, fontSize = 14.sp, color = MaterialTheme.colorScheme.tertiary)
                        Muted("  ·  ${s.time}", size = 13)
                    }
                    Text(s.message, fontSize = 14.sp)
                }
            }
        }
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
private fun NoticeList(vm: MainViewModel, onRetake: () -> Unit) {
    var all by remember { mutableStateOf(false) }
    val shown = if (all) vm.notices else vm.notices.take(4)
    shown.forEach { n -> NoticeCard(n, onGotIt = { vm.gotIt(n) }, onRetake = onRetake) }
    if (vm.notices.size > 4) {
        TextButton(onClick = { all = !all }) { Text(if (all) "Show fewer" else "Show all ${vm.notices.size}") }
    }
}

@Composable
private fun NoticeCard(n: Notice, onGotIt: () -> Unit, onRetake: () -> Unit) {
    val cleared = (n.kind == "stop" || n.kind == "retake") && !n.stillOpen
    val accent = when {
        cleared -> MaterialTheme.colorScheme.tertiary
        n.critical -> MaterialTheme.colorScheme.error
        else -> MaterialTheme.colorScheme.primary
    }
    val label = when (n.kind) {
        "stop" -> if (cleared) "CLEARED" else "HOLD WORK"
        "decision" -> "DECISION"
        "retake" -> if (cleared) "DONE" else "RETAKE"
        else -> if (n.critical) "URGENT" else "MESSAGE"
    }
    Card(
        Modifier.fillMaxWidth().padding(bottom = 8.dp),
        border = BorderStroke(if (!n.seen && !cleared) 2.dp else 1.dp, if (!n.seen && !cleared) accent else MaterialTheme.colorScheme.outline),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(label, color = accent, fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
                if (n.rooms.isNotEmpty()) Muted("  ·  Room ${n.rooms.joinToString(", ")}", size = 12)
            }
            Text(n.title, fontWeight = FontWeight.SemiBold, fontSize = 15.sp, modifier = Modifier.padding(top = 2.dp),
                color = if (cleared) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface)
            Text(n.body, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp),
                color = if (cleared) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface)
            if (!n.seen || (n.kind == "retake" && !cleared)) {
                Row(Modifier.padding(top = 6.dp)) {
                    if (n.kind == "retake" && !cleared) TextButton(onClick = onRetake) { Text("Retake photo") }
                    if (!n.seen) TextButton(onClick = onGotIt) { Text("Got it") }
                }
            }
        }
    }
}

@Composable
private fun RoomPicker(vm: MainViewModel) {
    var open by remember { mutableStateOf(false) }
    val current = vm.zones.firstOrNull { it.code == vm.zoneCode }
    Box {
        OutlinedButton(
            onClick = { open = true }, modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(10.dp),
            border = cardBorder,
        ) {
            Text(
                current?.let { "${it.code}  ${it.name}" }
                    ?: vm.zoneCode.takeIf { it.isNotBlank() }?.let { "Room $it" } // rooms not loaded yet (offline)
                    ?: "Pick a room (optional)",
                modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = if (vm.zoneCode.isBlank()) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface,
            )
            Text("▾", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            DropdownMenuItem(text = { Text("No room") }, onClick = { vm.setZone(""); open = false })
            vm.zones.forEach { z ->
                DropdownMenuItem(text = { Text("${z.code}  ${z.name}") }, onClick = { vm.setZone(z.code); open = false })
            }
        }
    }
}

@Composable
private fun BigButton(label: String, modifier: Modifier, enabled: Boolean = true, danger: Boolean = false, onClick: () -> Unit) {
    val colors = if (danger) ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error, contentColor = Color.White)
    else ButtonDefaults.buttonColors(
        containerColor = MaterialTheme.colorScheme.secondaryContainer, contentColor = MaterialTheme.colorScheme.onSecondaryContainer,
    )
    Button(onClick = onClick, enabled = enabled, colors = colors, modifier = modifier.height(72.dp), shape = RoundedCornerShape(10.dp),
        border = if (danger) null else cardBorder) {
        Text(label, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun DraftRow(d: Draft, onRemove: () -> Unit) {
    Card(
        Modifier.fillMaxWidth().padding(bottom = 8.dp), border = cardBorder,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Row(Modifier.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
            if (d.kind == Kind.PHOTO && d.file != null) {
                val thumb by produceState<Bitmap?>(null, d.file) { value = withContext(Dispatchers.IO) { thumbnail(d.file) } }
                Box(Modifier.size(56.dp).clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant)) {
                    thumb?.let { Image(it.asImageBitmap(), contentDescription = "Photo", contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize()) }
                }
                Spacer(Modifier.size(12.dp))
            }
            Column(Modifier.weight(1f)) {
                val title = when (d.kind) {
                    Kind.AUDIO -> "Voice memo · ${mmss(d.seconds)}"
                    Kind.TEXT -> "Note"
                    Kind.PHOTO -> "Photo"
                }
                Text(title, fontWeight = FontWeight.SemiBold)
                d.text?.let { Muted(it, size = 13) }
                when {
                    d.sending -> Muted("Sending…", size = 13)
                    d.error != null -> Text(d.error, color = MaterialTheme.colorScheme.error, fontSize = 13.sp)
                }
            }
            if (!d.sending) TextButton(onClick = onRemove) { Text("Remove") }
        }
    }
}

private fun mmss(s: Int) = "%d:%02d".format(s / 60, s % 60)

/** Small, upright preview of a camera photo (the original file is uploaded untouched). */
private fun thumbnail(file: File): Bitmap? = try {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(file.absolutePath, bounds)
    var sample = 1
    while (bounds.outWidth / (sample * 2) >= 160 && bounds.outHeight / (sample * 2) >= 160) sample *= 2
    val bmp = BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
    val degrees = when (ExifInterface(file.absolutePath).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
        ExifInterface.ORIENTATION_ROTATE_90 -> 90f
        ExifInterface.ORIENTATION_ROTATE_180 -> 180f
        ExifInterface.ORIENTATION_ROTATE_270 -> 270f
        else -> 0f
    }
    if (bmp == null || degrees == 0f) bmp
    else Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, Matrix().apply { postRotate(degrees) }, true)
} catch (e: Exception) {
    null
}
