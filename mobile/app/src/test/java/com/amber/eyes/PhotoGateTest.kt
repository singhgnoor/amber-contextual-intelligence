package com.amber.eyes

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.awt.Color
import java.awt.RenderingHints
import java.awt.image.BufferedImage
import java.io.File
import javax.imageio.ImageIO
import kotlin.math.max
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * The phone's photo gate gives the same verdicts as the portal's (backend/tests/test_photo_quality.py) on the
 * sample photos and on the same kinds of failure. The pixels are decoded with javax.imageio here instead of
 * Android's BitmapFactory; the checks are the same code the app runs.
 */
class PhotoGateTest {
    private val photos = File(System.getProperty("amber.photos") ?: "../../backend/projects/alpha-l3/photos")

    private fun verdict(img: BufferedImage): PhotoGate.Verdict {
        val scale = PhotoGate.ANALYSIS_SIZE.toDouble() / max(img.width, img.height)
        val small = if (scale < 1) resize(img, (img.width * scale).roundToInt(), (img.height * scale).roundToInt()) else img
        val px = IntArray(small.width * small.height)
        small.getRGB(0, 0, small.width, small.height, px, 0, small.width)
        return PhotoGate.assessPixels(px, small.width, small.height, img.width, img.height)
    }

    private fun resize(img: BufferedImage, w: Int, h: Int, smooth: Boolean = true): BufferedImage {
        val out = BufferedImage(w, h, BufferedImage.TYPE_INT_RGB)
        val g = out.createGraphics()
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,
            if (smooth) RenderingHints.VALUE_INTERPOLATION_BILINEAR else RenderingHints.VALUE_INTERPOLATION_NEAREST_NEIGHBOR)
        g.drawImage(img, 0, 0, w, h, null)
        g.dispose()
        return out
    }

    private fun read(name: String): BufferedImage = ImageIO.read(File(photos, name))

    @Test
    fun everySamplePhotoPassesExceptTheBlurredOne() {
        val all = photos.walkTopDown().filter { it.extension == "jpg" }.toList()
        assertEquals(10, all.size)
        for (f in all) {
            val v = verdict(ImageIO.read(f))
            if (f.name == "np-crah-blurred.jpg") assertEquals(listOf("blurry"), v.problems)
            else assertTrue("${f.name}: ${v.problems}", v.ok)
        }
    }

    @Test
    fun glareOverTheSubjectIsRefusedButALampAtTheEdgeIsNot() {
        fun withBlob(share: Double, centre: Boolean): BufferedImage {
            val img = resize(read("np-db3c-correct.jpg"), 4032, 2566)
            val r = sqrt(share * img.width * img.height / Math.PI)
            val cx = if (centre) img.width / 2.0 else r + 10
            val cy = if (centre) img.height / 2.0 else r + 10
            val g = img.createGraphics()
            g.color = Color.WHITE
            g.fillOval((cx - r).toInt(), (cy - r).toInt(), (2 * r).toInt(), (2 * r).toInt())
            g.dispose()
            return img
        }
        assertEquals(listOf("glare"), verdict(withBlob(0.08, centre = true)).problems)
        assertTrue(verdict(withBlob(0.12, centre = false)).ok)
        assertTrue(verdict(withBlob(0.02, centre = true)).ok)
    }

    @Test
    fun handShakeIsRefused() {
        // shake smears one way only; edges along it stay crisp (a real shaken phone photo scored 5.0, steady 128.6)
        val src = resize(read("np-db3c-correct.jpg"), 4032, 2566)
        fun shake(px: Int): BufferedImage {
            val out = BufferedImage(src.width, src.height, BufferedImage.TYPE_INT_RGB)
            val row = IntArray(src.width)
            for (y in 0 until src.height) {
                src.getRGB(0, y, src.width, 1, row, 0, src.width)
                for (x in 0 until src.width) {
                    var r = 0; var g = 0; var b = 0
                    for (k in 0 until px) {
                        val c = row[(x + k - px / 2).mod(src.width)]
                        r += (c shr 16) and 0xFF; g += (c shr 8) and 0xFF; b += c and 0xFF
                    }
                    out.setRGB(x, y, ((r / px) shl 16) or ((g / px) shl 8) or (b / px))
                }
            }
            return out
        }
        assertTrue(verdict(shake(10)).ok)
        assertEquals(listOf("blurry"), verdict(shake(80)).problems)
    }

    @Test
    fun darkTinyAndBlankPhotosAreRefused() {
        val src = read("np-db3c-correct.jpg")
        val dark = BufferedImage(src.width, src.height, BufferedImage.TYPE_INT_RGB)
        for (y in 0 until src.height) for (x in 0 until src.width) {
            val c = Color(src.getRGB(x, y))
            dark.setRGB(x, y, Color((c.red * 0.25).toInt(), (c.green * 0.25).toInt(), (c.blue * 0.25).toInt()).rgb)
        }
        assertEquals(listOf("too_dark"), verdict(dark).problems)
        assertEquals(listOf("too_small"), verdict(resize(src, 400, 255)).problems)
        val blank = BufferedImage(2000, 1500, BufferedImage.TYPE_INT_RGB).apply {
            createGraphics().apply { color = Color(120, 120, 120); fillRect(0, 0, 2000, 1500); dispose() }
        }
        assertEquals(listOf("blurry"), verdict(blank).problems)
        assertTrue(PhotoGate.MESSAGES.getValue("blurry").startsWith("The photo is blurry."))
    }
}
