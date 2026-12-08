package com.personal.mediasaver.data.engine

import com.personal.mediasaver.domain.model.MediaItemType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class MediaStoreExporterTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun `sanitizeFilename strips BiDi overrides control chars illegal chars and leading dots`() {
        assertEquals("nomedia", MediaStoreExporter.sanitizeFilename("...nomedia"))
        assertEquals("safe_name", MediaStoreExporter.sanitizeFilename("safe\u202E/name\u0000\u200B"))
        assertEquals("a_b_c", MediaStoreExporter.sanitizeFilename("a:b*c"))
        assertEquals("", MediaStoreExporter.sanitizeFilename("...."))
        assertTrue(MediaStoreExporter.sanitizeFilename("a".repeat(100)).length <= 48)
    }

    @Test
    fun `isWithinDirectory enforces canonical path confinement`() {
        val root = tempFolder.newFolder("downloads")
        val inside = File(root, "clip.mp4")
        val nested = File(File(root, "sub"), "img.jpg")
        val outside = File(tempFolder.root, "secret.txt")
        val traversal = File(root, "../secret.txt")

        assertTrue(MediaStoreExporter.isWithinDirectory(root, inside))
        assertTrue(MediaStoreExporter.isWithinDirectory(root, nested))
        assertFalse(MediaStoreExporter.isWithinDirectory(root, root))
        assertFalse(MediaStoreExporter.isWithinDirectory(root, outside))
        assertFalse(MediaStoreExporter.isWithinDirectory(root, traversal))
    }

    @Test
    fun `defaultMimeType covers video image and audio extensions`() {
        assertEquals("video/x-matroska", MediaStoreExporter.defaultMimeType(MediaItemType.VIDEO, "mkv"))
        assertEquals("video/quicktime", MediaStoreExporter.defaultMimeType(MediaItemType.VIDEO, "mov"))
        assertEquals("image/heic", MediaStoreExporter.defaultMimeType(MediaItemType.IMAGE, "heic"))
        assertEquals("image/avif", MediaStoreExporter.defaultMimeType(MediaItemType.IMAGE, "avif"))
        assertEquals("audio/opus", MediaStoreExporter.defaultMimeType(MediaItemType.AUDIO, "opus"))
        assertEquals("audio/flac", MediaStoreExporter.defaultMimeType(MediaItemType.AUDIO, "flac"))
        assertEquals("audio/webm", MediaStoreExporter.defaultMimeType(MediaItemType.AUDIO, "webm"))
    }
}
