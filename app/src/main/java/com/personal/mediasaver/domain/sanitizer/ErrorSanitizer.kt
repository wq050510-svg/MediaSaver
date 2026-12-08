package com.personal.mediasaver.domain.sanitizer

import java.net.URI

object ErrorSanitizer {

    private val PROXY_CREDS_REGEX = Regex("""://[^\s/@]+@""")
    private val AUTH_HEADER_REGEX = Regex(
        """(?i)(['"]?(?:proxy-)?authorization['"]?\s*[:=]\s*['"]?)(?:(?:basic|bearer|digest|token)\s+)?[^'"\r\n,}\]]+"""
    )
    private val COOKIE_HEADER_REGEX = Regex(
        """(?i)(['"]?(?:set-)?cookie['"]?\s*[:=]\s*['"]?)[^'"\r\n}\]]+"""
    )
    private val SENSITIVE_KV_REGEX = Regex(
        """(?i)\b(access_token|refresh_token|auth_token|id_token|api_key|apikey|sessionid|session_id|csrftoken|password|passwd|secret|proxy_pass|SESSDATA|bili_jct|ct0)\s*([=:])\s*['"]?[^\s&;,'"}\]]+"""
    )
    private val BEARER_TOKEN_REGEX = Regex(
        """(?i)\b(Bearer|Basic)\s+[A-Za-z0-9\-._~+/=]{6,}"""
    )

    fun redact(input: String?): String {
        if (input.isNullOrEmpty()) return ""
        var result = input
        result = PROXY_CREDS_REGEX.replace(result, "://***@")
        result = AUTH_HEADER_REGEX.replace(result, "$1***")
        result = COOKIE_HEADER_REGEX.replace(result, "$1***")
        result = SENSITIVE_KV_REGEX.replace(result, "$1$2***")
        result = BEARER_TOKEN_REGEX.replace(result, "$1 ***")
        return result
    }

    /**
     * Masks only the password component of a saved proxy URL for UI display,
     * e.g. `http://alice:secret@127.0.0.1:7890` -> `http://alice:****@127.0.0.1:7890`.
     */
    fun maskProxyUrl(proxyUrl: String): String {
        val trimmed = proxyUrl.trim()
        if (trimmed.isEmpty()) return ""
        val uri = runCatching { URI(trimmed) }.getOrNull() ?: return redact(trimmed)
        val rawUserInfo = uri.rawUserInfo ?: return trimmed
        val maskedUserInfo = if (rawUserInfo.contains(':')) {
            val user = rawUserInfo.substringBefore(':')
            "$user:****"
        } else {
            "****"
        }
        val scheme = uri.scheme ?: return redact(trimmed)
        val host = uri.host ?: return redact(trimmed)
        val portPart = if (uri.port != -1) ":${uri.port}" else ""
        val pathPart = uri.rawPath.orEmpty()
        return "$scheme://$maskedUserInfo@$host$portPart$pathPart"
    }
}
