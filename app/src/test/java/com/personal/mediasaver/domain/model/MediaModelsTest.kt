package com.personal.mediasaver.domain.model

import com.personal.mediasaver.MediaSaverApp
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaModelsTest {

    @Test
    fun `deserializes Python JSON contract into ParsedMedia`() {
        val json = Json { ignoreUnknownKeys = true }
        val payload = """
            {
              "status": "ok",
              "platform": "INSTAGRAM",
              "title": "Sunset Carousel",
              "author": "travel_user",
              "media_type": "MIXED",
              "items": [
                {"url": "https://cdn.example.com/1.jpg", "type": "IMAGE", "thumbnail": "https://cdn.example.com/1_t.jpg", "quality": "1080x1350"},
                {"url": "https://cdn.example.com/2.mp4", "type": "VIDEO", "thumbnail": "https://cdn.example.com/2_t.jpg", "quality": "1080p"}
              ],
              "error_message": ""
            }
        """.trimIndent()

        val parsed = json.decodeFromString<ParsedMedia>(payload)
        assertTrue(parsed.isSuccess)
        assertEquals(Platform.INSTAGRAM, parsed.platformEnum)
        assertEquals(MediaType.MIXED, parsed.mediaTypeEnum)
        assertEquals(2, parsed.items.size)
        assertEquals(MediaItemType.IMAGE, parsed.items[0].itemType)
        assertEquals(MediaItemType.VIDEO, parsed.items[1].itemType)
    }

    @Test
    fun `supports MediaType AUDIO and Platform shortName`() {
        assertEquals(MediaType.AUDIO, MediaType.fromRaw("AUDIO"))
        assertEquals("音频", MediaType.AUDIO.label)
        assertEquals("视频", MediaType.VIDEO.label)
        assertEquals("图集", MediaType.GALLERY.label)
        assertEquals("混排", MediaType.MIXED.label)

        assertEquals("X", Platform.X.shortName)
        assertEquals("抖音", Platform.DOUYIN.shortName)
        assertEquals("B站", Platform.BILIBILI.shortName)
        assertEquals("YouTube", Platform.YOUTUBE.shortName)
        assertEquals("Instagram", Platform.INSTAGRAM.shortName)
        assertTrue(Platform.YOUTUBE.defaultOverseasProxy)
        assertTrue(Platform.supportedPlatforms.contains(Platform.YOUTUBE))
    }

    @Test
    fun `formats ParsedMedia duration and identifies overseas YouTube image hosts`() {
        assertEquals("", ParsedMedia(duration = 0).formattedDuration)
        assertEquals("00:18", ParsedMedia(duration = 18).formattedDuration)
        assertEquals("04:05", ParsedMedia(duration = 245).formattedDuration)
        assertEquals("1:01:01", ParsedMedia(duration = 3661).formattedDuration)

        assertTrue(MediaSaverApp.isOverseasImageHost("i.ytimg.com"))
        assertTrue(MediaSaverApp.isOverseasImageHost("yt3.ggpht.com"))
        assertTrue(MediaSaverApp.isOverseasImageHost("youtu.be"))
        assertFalse(MediaSaverApp.isOverseasImageHost("i0.hdslb.com"))
        assertFalse(MediaSaverApp.isOverseasImageHost("p3-sign.douyinpic.com"))
    }

    @Test
    fun `parses ThemeMode keys with safe fallback to SYSTEM`() {
        assertEquals(ThemeMode.DARK, ThemeMode.fromKey("dark"))
        assertEquals(ThemeMode.LIGHT, ThemeMode.fromKey("LIGHT"))
        assertEquals(ThemeMode.SYSTEM, ThemeMode.fromKey("system"))
        assertEquals(ThemeMode.SYSTEM, ThemeMode.fromKey(null))
        assertEquals(ThemeMode.SYSTEM, ThemeMode.fromKey("unknown_mode"))
    }

    @Test
    fun `validates ProxySettings IPv6 and strict port bounds`() {
        assertTrue(ProxySettings.isValidProxyUrl("http://[::1]:7890"))
        assertTrue(ProxySettings.isValidProxyUrl("https://[::1]:65535"))
        assertTrue(ProxySettings.isValidProxyUrl("socks5h://user:pass@[fe80::1]:1"))
        assertFalse(ProxySettings.isValidProxyUrl("http://[::1]:0"))
        assertFalse(ProxySettings.isValidProxyUrl("http://[::1]:65536"))
        assertFalse(ProxySettings.isValidProxyUrl("http://[]:7890"))
        assertFalse(ProxySettings.isValidProxyUrl("http://127.0.0.1"))
    }
}
