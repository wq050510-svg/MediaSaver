package com.personal.mediasaver.domain.sanitizer

import com.personal.mediasaver.domain.model.Platform
import com.personal.mediasaver.domain.model.ProxySettings
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UrlSanitizerTest {

    @Test
    fun `extracts and cleans Douyin short link from dirty share text`() {
        val dirty = "5.89 复制打开抖音，看看【旅行日记的作品】秋天的喀纳斯太美了！ https://v.douyin.com/iRNB8x9K/ 02/15 q@R.kP Hic:/"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.DOUYIN, result!!.platform)
        assertEquals("https://v.douyin.com/iRNB8x9K/", result.cleanUrl)
    }

    @Test
    fun `does not capture glued Chinese text or punctuation after URL`() {
        val glued = "https://v.douyin.com/abc123/复制此链接，打开Dou音搜索"
        val result = UrlSanitizer.extractAndSanitize(glued)

        assertNotNull(result)
        assertEquals(Platform.DOUYIN, result!!.platform)
        assertEquals("https://v.douyin.com/abc123/", result.cleanUrl)
    }

    @Test
    fun `extracts Douyin note link and preserves item_ids while stripping tracking params`() {
        val dirty = "快看这个图文 https://www.douyin.com/note/7345678901234567890?item_ids=7345678901234567890&previous_page=app_code_link&enter_from=share&utm_source=copy。"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.DOUYIN, result!!.platform)
        assertEquals("https://www.douyin.com/note/7345678901234567890?item_ids=7345678901234567890", result.cleanUrl)
    }

    @Test
    fun `extracts Bilibili b23 short link from dirty share copy`() {
        val dirty = "【4K60帧演示视频-哔哩哔哩】 https://b23.tv/AbCdEfG?share_source=copy_web&vd_source=abcdef123456"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.BILIBILI, result!!.platform)
        assertEquals("https://b23.tv/AbCdEfG", result.cleanUrl)
    }

    @Test
    fun `preserves Bilibili multi-part page parameter while removing tracking params`() {
        val dirty = "推荐合集 https://www.bilibili.com/video/BV1GJ411x7h7/?p=3&spm_id_from=333.999.0.0&vd_source=12345&buvid=XY999"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.BILIBILI, result!!.platform)
        assertEquals("https://www.bilibili.com/video/BV1GJ411x7h7?p=3", result.cleanUrl)
    }

    @Test
    fun `extracts bare Bilibili BV id without scheme`() {
        val dirty = "这个视频不错，去搜一下 BV1xx411c7mD 看看！"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.BILIBILI, result!!.platform)
        assertEquals("https://www.bilibili.com/video/BV1xx411c7mD", result.cleanUrl)
    }

    @Test
    fun `falls back to bare BV id when unrelated UNKNOWN URL appears in text`() {
        val dirty = "主页 https://example.com/blog 里的视频编号 BV1GJ411x7h7 很好看"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.BILIBILI, result!!.platform)
        assertEquals("https://www.bilibili.com/video/BV1GJ411x7h7", result.cleanUrl)
    }

    @Test
    fun `extracts X link and strips s and t tracking parameters`() {
        val dirty = "Check out this thread: https://x.com/NASA/status/1845678901234567890?s=46&t=AbCdEfGhIjKlMnOpQrStUv!"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.X, result!!.platform)
        assertEquals("https://x.com/NASA/status/1845678901234567890", result.cleanUrl)
    }

    @Test
    fun `normalizes www fxtwitter vxtwitter fixupx and ddinstagram aliases`() {
        val xCases = listOf(
            "https://fxtwitter.com/elonmusk/status/1800000000000000000?s=20&ref_src=twsrc",
            "https://www.fxtwitter.com/elonmusk/status/1800000000000000000?s=20",
            "https://www.vxtwitter.com/elonmusk/status/1800000000000000000",
            "https://www.fixupx.com/elonmusk/status/1800000000000000000",
        )
        for (input in xCases) {
            val result = UrlSanitizer.extractAndSanitize(input)
            assertNotNull(result)
            assertEquals(Platform.X, result!!.platform)
            assertEquals("https://x.com/elonmusk/status/1800000000000000000", result.cleanUrl)
        }

        val igResult = UrlSanitizer.extractAndSanitize("https://www.ddinstagram.com/p/C9aBcDeFgHi/?img_index=2&igsh=xyz")
        assertNotNull(igResult)
        assertEquals(Platform.INSTAGRAM, igResult!!.platform)
        assertEquals("https://www.instagram.com/p/C9aBcDeFgHi?img_index=2", igResult.cleanUrl)
    }

    @Test
    fun `extracts Instagram reel link and strips igsh parameter`() {
        val dirty = "看看这个 Reel https://www.instagram.com/reel/C8xYzAb12Cd/?igsh=MzRlODBiNWFlZA==&utm_source=ig_web_copy_link"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.INSTAGRAM, result!!.platform)
        assertEquals("https://www.instagram.com/reel/C8xYzAb12Cd", result.cleanUrl)
    }

    @Test
    fun `extracts YouTube watch shorts youtu_be music and m_youtube links while stripping si tracking`() {
        val watch = UrlSanitizer.extractAndSanitize(
            "Check out this video https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=AbCdEf123&feature=share&ab_channel=Rick!"
        )
        assertNotNull(watch)
        assertEquals(Platform.YOUTUBE, watch!!.platform)
        assertEquals("https://www.youtube.com/watch?v=dQw4w9WgXcQ", watch.cleanUrl)

        val shortLink = UrlSanitizer.extractAndSanitize("分享给你 https://youtu.be/dQw4w9WgXcQ?si=xyz987")
        assertNotNull(shortLink)
        assertEquals(Platform.YOUTUBE, shortLink!!.platform)
        assertEquals("https://youtu.be/dQw4w9WgXcQ", shortLink.cleanUrl)

        val shorts = UrlSanitizer.extractAndSanitize("https://m.youtube.com/shorts/AbCdEf12345?si=track&feature=share")
        assertNotNull(shorts)
        assertEquals(Platform.YOUTUBE, shorts!!.platform)
        assertEquals("https://www.youtube.com/shorts/AbCdEf12345", shorts.cleanUrl)

        val music = UrlSanitizer.extractAndSanitize("https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RDAMVM123&si=abc")
        assertNotNull(music)
        assertEquals(Platform.YOUTUBE, music!!.platform)
        assertEquals("https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RDAMVM123", music.cleanUrl)
    }

    @Test
    fun `preserves percent-encoded query chars and non-tracking params on UNKNOWN URLs`() {
        val dirty = "Visit https://example.com/watch?v=abc&t=45&s=hd&mid=7&next=a%26b%3Dc&utm_source=test"
        val result = UrlSanitizer.extractAndSanitize(dirty)

        assertNotNull(result)
        assertEquals(Platform.UNKNOWN, result!!.platform)
        assertEquals("https://example.com/watch?v=abc&t=45&s=hd&mid=7&next=a%26b%3Dc", result.cleanUrl)
    }

    @Test
    fun `blocks SSRF loopback private and link-local addresses`() {
        val unsafeUrls = listOf(
            "http://127.0.0.1:8080/admin",
            "http://localhost/secret",
            "http://sub.localhost:9000/api",
            "http://10.0.0.1/internal",
            "http://192.168.1.1/router",
            "http://172.16.0.1/lan",
            "http://172.31.255.254/lan",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]:8080/secret",
            "http://[fe80::1]/",
            "http://[fc00::1]/",
            "http://[::ffff:127.0.0.1]/",
            "http://2130706433/admin",
            "http://127.1/admin",
        )
        for (url in unsafeUrls) {
            assertFalse("Expected unsafe URL to be rejected: $url", UrlSanitizer.isSafeExternalUrl(url))
            assertNull("Expected extractAndSanitize to ignore unsafe URL: $url", UrlSanitizer.extractAndSanitize(url))
        }

        assertTrue(UrlSanitizer.isSafeExternalUrl("https://www.bilibili.com/video/BV1GJ411x7h7"))
        assertTrue(UrlSanitizer.isSafeExternalUrl("https://172.32.0.1/public"))
    }

    @Test
    fun `returns null for blank or text without links`() {
        assertNull(UrlSanitizer.extractAndSanitize(null))
        assertNull(UrlSanitizer.extractAndSanitize("   "))
        assertNull(UrlSanitizer.extractAndSanitize("这是一段没有链接的普通中文文本"))
    }

    @Test
    fun `proxy validation and split tunneling work as specified`() {
        assertTrue(ProxySettings.isValidProxyUrl("http://127.0.0.1:7890"))
        assertTrue(ProxySettings.isValidProxyUrl("https://proxy.example.com:8443"))
        assertTrue(ProxySettings.isValidProxyUrl("socks5://127.0.0.1:10808"))
        assertTrue(ProxySettings.isValidProxyUrl("socks5h://192.168.1.5:7891"))
        assertTrue(ProxySettings.isValidProxyUrl("http://[::1]:7890"))
        assertTrue(ProxySettings.isValidProxyUrl("socks5://user:pass@[::1]:1080"))
        assertFalse(ProxySettings.isValidProxyUrl("127.0.0.1:7890"))
        assertFalse(ProxySettings.isValidProxyUrl("ftp://127.0.0.1:21"))
        assertFalse(ProxySettings.isValidProxyUrl("http://127.0.0.1:0"))
        assertFalse(ProxySettings.isValidProxyUrl("http://127.0.0.1:65536"))
        assertFalse(ProxySettings.isValidProxyUrl("http://127.0.0.1:99999"))
        assertFalse(ProxySettings.isValidProxyUrl("http://127.0.0.1:7890/extra"))
        assertFalse(ProxySettings.isValidProxyUrl("http://127.0.0.1:7890\nX-Inject: 1"))
        assertFalse(ProxySettings.isValidProxyUrl(""))

        val splitEnabled = ProxySettings(
            enabled = true,
            proxyUrl = "http://127.0.0.1:7890",
            onlyOverseas = true,
        )
        assertNull(splitEnabled.resolveProxyFor(Platform.DOUYIN))
        assertNull(splitEnabled.resolveProxyFor(Platform.BILIBILI))
        assertEquals("http://127.0.0.1:7890", splitEnabled.resolveProxyFor(Platform.YOUTUBE))
        assertEquals("http://127.0.0.1:7890", splitEnabled.resolveProxyFor(Platform.X))
        assertEquals("http://127.0.0.1:7890", splitEnabled.resolveProxyFor(Platform.INSTAGRAM))

        val globalEnabled = splitEnabled.copy(onlyOverseas = false)
        assertEquals("http://127.0.0.1:7890", globalEnabled.resolveProxyFor(Platform.DOUYIN))
        assertEquals("http://127.0.0.1:7890", globalEnabled.resolveProxyFor(Platform.BILIBILI))
    }
}
