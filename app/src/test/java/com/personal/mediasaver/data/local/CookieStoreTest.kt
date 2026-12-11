package com.personal.mediasaver.data.local

import com.personal.mediasaver.domain.model.Platform
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CookieStoreTest {

    @Test
    fun `builds valid deduplicated Netscape cookie file from WebView headers`() {
        val (content, count) = CookieStore.buildNetscapeCookieFile(
            domainCookies = listOf(
                ".youtube.com" to "SID=abc123; SAPISID=xyz789; PREF=f6=400",
                ".youtube.com" to "SID=updated_sid; LOGIN_INFO=ok",
                ".google.com" to "NID=511",
            ),
            expiryEpochSeconds = 1900000000L,
        )

        assertEquals(5, count)
        assertTrue(content.startsWith("# Netscape HTTP Cookie File"))
        assertTrue(content.contains(".youtube.com\tTRUE\t/\tTRUE\t1900000000\tSID\tupdated_sid"))
        assertFalse(content.contains("abc123"))
        assertTrue(content.contains(".google.com\tTRUE\t/\tTRUE\t1900000000\tNID\t511"))
        assertEquals(5, CookieStore.countNetscapeEntries(content))
    }

    @Test
    fun `validates imported Netscape cookies_txt and raw Cookie header fallback`() {
        val sampleNetscape = """
            # Netscape HTTP Cookie File
            #HttpOnly_.youtube.com	TRUE	/	TRUE	1900000000	LOGIN_INFO	secret_token
            .youtube.com	TRUE	/	TRUE	1900000000	SID	sid_value
            invalid short line
        """.trimIndent()

        val (normalized, count) = CookieStore.validateAndNormalizeNetscapeText(
            rawText = sampleNetscape,
            defaultDomain = ".youtube.com",
        )
        assertEquals(2, count)
        assertTrue(normalized.contains("#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t1900000000\tLOGIN_INFO\tsecret_token"))

        val (fromHeader, headerCount) = CookieStore.validateAndNormalizeNetscapeText(
            rawText = "Cookie: SID=aaa; SAPISID=bbb",
            defaultDomain = ".youtube.com",
        )
        assertEquals(2, headerCount)
        assertTrue(fromHeader.contains(".youtube.com\tTRUE\t/\tTRUE"))

        val (_, emptyCount) = CookieStore.validateAndNormalizeNetscapeText(
            rawText = "not a valid cookie file\njust plain text",
            defaultDomain = ".youtube.com",
        )
        assertEquals(0, emptyCount)
    }

    @Test
    fun `detects expected auth cookies per platform`() {
        assertTrue(
            CookieStore.hasExpectedAuthCookie(
                Platform.YOUTUBE,
                listOf(".youtube.com" to "PREF=1; SAPISID=xyz"),
            )
        )
        assertFalse(
            CookieStore.hasExpectedAuthCookie(
                Platform.YOUTUBE,
                listOf(".youtube.com" to "PREF=1; VISITOR_INFO1_LIVE=anon"),
            )
        )
        assertTrue(
            CookieStore.hasExpectedAuthCookie(
                Platform.BILIBILI,
                listOf(".bilibili.com" to "SESSDATA=abc; bili_jct=def"),
            )
        )
    }
}
