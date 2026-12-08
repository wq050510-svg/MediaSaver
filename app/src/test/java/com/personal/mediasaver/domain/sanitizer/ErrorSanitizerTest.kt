package com.personal.mediasaver.domain.sanitizer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ErrorSanitizerTest {

    @Test
    fun `redacts proxy credentials auth headers cookies and sensitive tokens`() {
        val raw = """
            Failed connecting via http://alice:superSecret123@127.0.0.1:7890
            Backup socks5h://bob:pass456@192.168.1.2:1080
            Proxy-Authorization: Basic YWxpY2U6c2VjcmV0
            Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig
            Cookie: SESSDATA=mySecretSession; bili_jct=csrfTokenValue
            url?access_token=tok_987654321&ok=1
        """.trimIndent()

        val safe = ErrorSanitizer.redact(raw)
        assertFalse(safe.contains("superSecret123"))
        assertFalse(safe.contains("bob:pass456"))
        assertFalse(safe.contains("YWxpY2U6c2VjcmV0"))
        assertFalse(safe.contains("eyJhbGciOiJIUzI1NiJ9"))
        assertFalse(safe.contains("mySecretSession"))
        assertFalse(safe.contains("tok_987654321"))
        assertTrue(safe.contains("http://***@127.0.0.1:7890"))
        assertTrue(safe.contains("socks5h://***@192.168.1.2:1080"))
    }

    @Test
    fun `maskProxyUrl hides only password while keeping host and username visible`() {
        assertEquals(
            "http://alice:****@127.0.0.1:7890",
            ErrorSanitizer.maskProxyUrl("http://alice:secret@127.0.0.1:7890"),
        )
        assertEquals(
            "socks5://****@[::1]:1080",
            ErrorSanitizer.maskProxyUrl("socks5://tokenonly@[::1]:1080"),
        )
        assertEquals(
            "http://127.0.0.1:7890",
            ErrorSanitizer.maskProxyUrl("http://127.0.0.1:7890"),
        )
    }
}
