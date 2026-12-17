package com.amber.eyes

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.io.File
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * The photo quality gate, on the phone: runs the moment the camera app returns, so a worker whose photo is too
 * blurred, dark or glared to read is asked to retake it while still standing at the equipment.
 *
 * Same checks and numbers as the portal's backend/src/amber_site/photo_quality.py, which runs them again on
 * upload (for the web form and older app versions). Keep the two in step.
 */
object PhotoGate {
    const val ANALYSIS_SIZE = 1024
    private const val GLARE_GRID = 128
    private const val MIN_SIDE = 480
    private const val DARK_MEAN = 45.0
    private const val DARK_P90 = 90.0
    private const val BRIGHT_MEAN = 235.0
    private const val WASHED_SHARP = 15.0
    private const val BLUR_MIN = 12.0
    private const val GLARE_LEVEL = 252.0
    private const val GLARE_AREA = 0.04
    private const val TILES = 8

    val MESSAGES = mapOf(
        "unreadable_file" to "This file isn't a photo the portal can open. Take the photo again with the phone camera.",
        "too_small" to "The photo is too small to read. Retake it with the phone camera at full size.",
        "too_dark" to "Too dark to read. Turn on the flash or a work light, then retake.",
        "washed_out" to "The photo is washed out. Step out of the direct light, then retake.",
        "blurry" to "The photo is blurry. Hold the phone still, tap the screen on the label to focus, then retake.",
        "glare" to "Glare is covering part of the photo. Tilt the phone or step to one side so the light doesn't reflect, then retake.",
    )

    data class Verdict(val problems: List<String>, val sharpness: Double = 0.0) {
        val ok get() = problems.isEmpty()
        /** The first problem is the one to fix first. */
        val message get() = MESSAGES[problems.firstOrNull() ?: "blurry"]!!
    }

    /** Never throws: a file that can't be decoded is "unreadable_file". */
    fun assess(file: File): Verdict = try {
        assessOrThrow(file)
    } catch (e: Throwable) {
        Verdict(listOf("unreadable_file"))
    }

    private fun assessOrThrow(file: File): Verdict {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, bounds)
        val w0 = bounds.outWidth
        val h0 = bounds.outHeight
        if (w0 <= 0 || h0 <= 0) return Verdict(listOf("unreadable_file"))
        // decode at a power-of-two size at least ANALYSIS_SIZE long, then scale to exactly ANALYSIS_SIZE
        var sample = 1
        while (max(w0, h0) / (sample * 2) >= ANALYSIS_SIZE) sample *= 2
        val decoded = BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
            ?: return Verdict(listOf("unreadable_file"))
        val scale = ANALYSIS_SIZE.toDouble() / max(decoded.width, decoded.height)
        val bmp = if (scale < 1) {
            Bitmap.createScaledBitmap(decoded, max(1, (decoded.width * scale).roundToInt()), max(1, (decoded.height * scale).roundToInt()), true)
                .also { if (it !== decoded) decoded.recycle() }
        } else decoded
        val w = bmp.width
        val h = bmp.height
        val px = IntArray(w * h)
        bmp.getPixels(px, 0, w, 0, 0, w, h)
        bmp.recycle()
        return assessPixels(px, w, h, w0, h0)
    }

    /**
     * The checks on decoded pixels: [px] is ARGB, [w] x [h] with the long side ANALYSIS_SIZE (or smaller, never
     * upscaled); [w0] x [h0] is the original photo's size. Plain Kotlin, so it is unit-tested on the JVM.
     */
    fun assessPixels(px: IntArray, w: Int, h: Int, w0: Int, h0: Int): Verdict {
        // the same luma as Pillow's "L": (299 R + 587 G + 114 B) / 1000
        val g = FloatArray(w * h)
        val hist = IntArray(256)
        var sum = 0.0
        for (i in px.indices) {
            val c = px[i]
            val l = (((c shr 16) and 0xFF) * 299 + ((c shr 8) and 0xFF) * 587 + (c and 0xFF) * 114) / 1000
            g[i] = l.toFloat()
            hist[l]++
            sum += l
        }
        val mean = sum / g.size
        val p90 = histPercentile(hist, g.size, 0.9)
        val sharp = sharpness(g, w, h)
        val glare = glareShare(g, w, h)

        val codes = mutableListOf<String>()
        if (min(w0, h0) < MIN_SIDE) codes += "too_small"
        if (mean < DARK_MEAN && p90 < DARK_P90) codes += "too_dark"
        else if (mean > BRIGHT_MEAN && sharp < WASHED_SHARP) codes += "washed_out"
        if (glare >= GLARE_AREA) codes += "glare"
        if (sharp < BLUR_MIN && "too_dark" !in codes && "washed_out" !in codes) codes += "blurry"
        return Verdict(codes, sharp)
    }

    /** numpy.percentile (linear) over integer values held as a histogram. */
    private fun histPercentile(hist: IntArray, n: Int, q: Double): Double {
        val pos = q * (n - 1)
        val lo = pos.toLong()
        val frac = pos - lo
        fun kth(k: Long): Int {
            var seen = 0L
            for (v in 0..255) {
                seen += hist[v]
                if (seen > k) return v
            }
            return 255
        }
        val a = kth(lo)
        val b = if (frac > 0) kth(lo + 1) else a
        return a + (b - a) * frac
    }

    /**
     * 90th percentile over an 8x8 grid of tiles of the second derivative's variance in the tile's weaker direction
     * (across or down). Hand shake smears one way only, so the weaker direction is what shows it.
     */
    private fun sharpness(g: FloatArray, w: Int, h: Int): Double {
        if (w < 3 || h < 3) return 0.0
        val lw = w - 2
        val lh = h - 2
        val th = max(1, lh / TILES)
        val tw = max(1, lw / TILES)
        val vars = ArrayList<Double>(TILES * TILES)
        var r = 0
        while (r < th * TILES && r < lh) {
            var c = 0
            while (c < tw * TILES && c < lw) {
                var sx = 0.0
                var sx2 = 0.0
                var sy = 0.0
                var sy2 = 0.0
                var n = 0
                for (y in r until min(r + th, lh)) {
                    val yy = y + 1
                    for (x in c until min(c + tw, lw)) {
                        val xx = x + 1
                        val i = yy * w + xx
                        val dxx = (g[i - 1] - 2 * g[i] + g[i + 1]).toDouble()
                        val dyy = (g[i - w] - 2 * g[i] + g[i + w]).toDouble()
                        sx += dxx; sx2 += dxx * dxx
                        sy += dyy; sy2 += dyy * dyy
                        n++
                    }
                }
                if (n > 0) {
                    val mx = sx / n
                    val my = sy / n
                    vars += min(sx2 / n - mx * mx, sy2 / n - my * my)
                }
                c += tw
            }
            r += th
        }
        if (vars.isEmpty()) return 0.0
        vars.sort()
        val pos = 0.9 * (vars.size - 1)
        val lo = pos.toInt()
        val hi = min(lo + 1, vars.size - 1)
        return vars[lo] + (vars[hi] - vars[lo]) * (pos - lo)
    }

    /** Share of the frame covered by the largest clipped-white patch that reaches the middle third; 0 if none. */
    private fun glareShare(g: FloatArray, w: Int, h: Int): Double {
        val scale = GLARE_GRID.toDouble() / max(w, h)
        val gh = max(1, (h * scale).roundToInt())
        val gw = max(1, (w * scale).roundToInt())
        val ys = IntArray(gh + 1) { (it.toLong() * h / gh).toInt() }
        val xs = IntArray(gw + 1) { (it.toLong() * w / gw).toInt() }
        val mask = BooleanArray(gh * gw)
        for (cy in 0 until gh) for (cx in 0 until gw) {
            var s = 0.0
            var n = 0
            for (y in ys[cy] until ys[cy + 1]) for (x in xs[cx] until xs[cx + 1]) { s += g[y * w + x]; n++ }
            mask[cy * gw + cx] = n > 0 && s / n >= GLARE_LEVEL
        }
        val seen = BooleanArray(gh * gw)
        val y0 = gh / 3
        val y1 = gh - gh / 3
        val x0 = gw / 3
        val x1 = gw - gw / 3
        val queue = IntArray(gh * gw)
        var best = 0
        for (start in mask.indices) {
            if (!mask[start] || seen[start]) continue
            seen[start] = true
            var head = 0
            var tail = 0
            queue[tail++] = start
            var size = 0
            var central = false
            while (head < tail) {
                val p = queue[head++]
                val y = p / gw
                val x = p % gw
                size++
                if (y in y0 until y1 && x in x0 until x1) central = true
                if (y + 1 < gh) { val q = p + gw; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
                if (y > 0) { val q = p - gw; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
                if (x + 1 < gw) { val q = p + 1; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
                if (x > 0) { val q = p - 1; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
            }
            if (central) best = max(best, size)
        }
        return best.toDouble() / (gh * gw)
    }
}
