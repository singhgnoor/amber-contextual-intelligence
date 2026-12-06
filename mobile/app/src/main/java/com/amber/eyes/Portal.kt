package com.amber.eyes

import org.json.JSONException
import org.json.JSONObject
import java.io.BufferedOutputStream
import java.io.File
import java.io.IOException
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URI
import java.net.URL
import java.net.URLDecoder
import java.net.URLEncoder
import java.net.UnknownHostException
import java.util.UUID
import javax.net.ssl.SSLException

/** Where the portal is: "https://abc.trycloudflare.com" plus the project named in the link, if any. */
data class PortalAddress(val base: String, val project: String?)

data class Zone(val code: String, val name: String)

/** A message a worker can act on. */
class PortalError(message: String) : Exception(message)

object PortalLink {
    private val ipv4 = Regex("""\d{1,3}(\.\d{1,3}){3}""")

    /**
     * Accepts what a worker types or what the dashboard's QR holds ("https://x.trycloudflare.com/upload?project=alpha-l3")
     * and keeps only scheme, host, port and the project. [requireScheme] is for scanned codes, so a site marker QR
     * like "QR-L3-304" isn't mistaken for a web address.
     */
    fun parse(raw: String, requireScheme: Boolean = false): PortalAddress? {
        var s = raw.trim()
        if (s.isEmpty()) return null
        if (!s.contains("://")) {
            if (requireScheme) return null
            val host = s.substringBefore('/').substringBefore('?').substringBefore(':')
            val local = host == "localhost" || ipv4.matches(host)
            s = (if (local) "http://" else "https://") + s
        }
        val uri = try { URI(s) } catch (e: Exception) { return null }
        val scheme = uri.scheme?.lowercase() ?: return null
        if (scheme != "http" && scheme != "https") return null
        val host = uri.host ?: return null
        if (host != "localhost" && !host.contains('.') && !host.startsWith("[")) return null
        val port = if (uri.port == -1) "" else ":${uri.port}"
        val project = uri.rawQuery?.split('&')
            ?.map { it.split('=', limit = 2) }
            ?.firstOrNull { it.size == 2 && it[0] == "project" }
            ?.get(1)
            ?.let { URLDecoder.decode(it, "UTF-8") }
            ?.takeIf { it.isNotBlank() }
        return PortalAddress("$scheme://$host$port", project)
    }
}

class PortalClient(private val base: String) {

    /** Checks the link really is the Amber portal; returns the server's default project. */
    fun health(): String? {
        val json = get("/api/health", 20_000)
        if (!json.optBoolean("ok")) throw PortalError("This link isn't the Amber site portal.")
        return json.optString("project").takeIf { it.isNotBlank() }
    }

    fun zones(project: String): List<Zone> {
        val zones = get("/api/projects/${enc(project)}/map", 30_000).getJSONObject("result").getJSONArray("zones")
        return (0 until zones.length()).map { zones.getJSONObject(it) }
            .map { Zone(it.getString("code"), it.optString("name")) }
            .sortedBy { it.code }
    }

    /**
     * Sends one capture. The server runs its whole pipeline before answering (often 10-30 s), so the read timeout
     * is long. [clientId] stays the same on a retry, so the server never stores the same item twice.
     */
    fun upload(project: String, kind: String, clientId: String, deviceId: String, capturedAt: String,
               zoneCode: String?, text: String?, file: File?, mime: String?): String {
        val boundary = "EyesOfAmber" + UUID.randomUUID().toString().replace("-", "")
        val head = StringBuilder()
        fun field(name: String, value: String) {
            head.append("--").append(boundary).append("\r\n")
                .append("Content-Disposition: form-data; name=\"").append(name).append("\"\r\n\r\n")
                .append(value).append("\r\n")
        }
        field("kind", kind)
        field("uploaded_via", "app")  // the portal records where a capture came from
        field("client_capture_id", clientId)
        field("device_id", deviceId)
        field("captured_at", capturedAt)
        if (!zoneCode.isNullOrBlank()) field("zone_code", zoneCode)
        if (!text.isNullOrBlank()) field("text", text)
        if (file != null) {
            head.append("--").append(boundary).append("\r\n")
                .append("Content-Disposition: form-data; name=\"file\"; filename=\"").append(file.name).append("\"\r\n")
                .append("Content-Type: ").append(mime ?: "application/octet-stream").append("\r\n\r\n")
        }
        val headBytes = head.toString().toByteArray(Charsets.UTF_8)
        val tailBytes = ((if (file != null) "\r\n" else "") + "--$boundary--\r\n").toByteArray(Charsets.UTF_8)
        val length = headBytes.size.toLong() + (file?.length() ?: 0L) + tailBytes.size

        val json = call("/api/projects/${enc(project)}/captures", 150_000, SEND_AGAIN) { c ->
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            c.setFixedLengthStreamingMode(length)
            BufferedOutputStream(c.outputStream, 64 * 1024).use { out ->
                out.write(headBytes)
                file?.inputStream()?.use { it.copyTo(out, 64 * 1024) }
                out.write(tailBytes)
            }
        }
        return summarize(json)
    }

    /** One line for the worker: what the server made of it. */
    private fun summarize(json: JSONObject): String {
        val result = json.optJSONObject("result") ?: return "Sent to the site manager."
        val first = listOf("decisions", "observations")
            .mapNotNull { result.optJSONArray(it) }
            .flatMap { arr -> (0 until arr.length()).map { arr.getJSONObject(it) } }
            .firstNotNullOfOrNull { it.optString("summary").takeIf { s -> s.isNotBlank() && s != "null" } }
        return when {
            first != null -> "Recorded: $first"
            else -> "Sent. The site manager will look at it."
        }
    }

    private fun get(path: String, readTimeoutMs: Int): JSONObject = call(path, readTimeoutMs, "Try again.") { it.requestMethod = "GET" }

    /** [again] says how to retry from the screen the call came from: "Tap Send again" only where there is a Send button. */
    private fun call(path: String, readTimeoutMs: Int, again: String, send: (HttpURLConnection) -> Unit): JSONObject {
        val c = (URL(base + path).openConnection() as HttpURLConnection)
        c.connectTimeout = 15_000
        c.readTimeout = readTimeoutMs
        c.setRequestProperty("Accept", "application/json")
        try {
            send(c)
            val code = c.responseCode
            val body = (if (code in 200..299) c.inputStream else c.errorStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            val json = try { JSONObject(body) } catch (e: JSONException) { null }
            if (code in 200..299) {
                return json ?: throw PortalError("That link answered, but it isn't the Amber site portal.")
            }
            val serverMsg = json?.optString("error")?.takeIf { it.isNotBlank() }
                ?: json?.opt("detail")?.toString()?.takeIf { it.isNotBlank() }
            throw PortalError(
                when {
                    serverMsg != null -> serverMsg
                    code == 404 -> "That link isn't the Amber site portal."
                    // 524/504: the tunnel is fine but the portal was slow (busy reading other captures)
                    code == 524 || code == 504 -> "The portal is busy and didn't answer in time. $again"
                    code >= 500 -> "The portal link isn't working right now (error $code). Ask the site manager for the new QR code."
                    else -> "The portal said no (error $code)."
                }
            )
        } catch (e: PortalError) {
            throw e
        } catch (e: UnknownHostException) {
            throw PortalError("Can't find the portal. Check your internet, or scan the site manager's QR code again (the link changes when the portal restarts).")
        } catch (e: SocketTimeoutException) {
            throw PortalError("The portal took too long to answer. $again")
        } catch (e: ConnectException) {
            throw PortalError("Can't reach the portal. Check your internet, or scan the QR code again.")
        } catch (e: SSLException) {
            throw PortalError("Secure connection failed. Check the link, or scan the QR code again.")
        } catch (e: IOException) {
            throw PortalError("Connection problem: ${e.message ?: "network error"}. Try again.")
        } finally {
            c.disconnect()
        }
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    private companion object {
        const val SEND_AGAIN = "Tap Send again (it won't be stored twice)."
    }
}
