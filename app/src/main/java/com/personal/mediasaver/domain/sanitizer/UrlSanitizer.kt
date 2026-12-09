package com.personal.mediasaver.domain.sanitizer

import com.personal.mediasaver.domain.model.Platform
import java.net.URI

data class SanitizedLink(
    val cleanUrl: String,
    val platform: Platform,
    val rawUrl: String,
)

private data class ParsedUrlParts(
    val scheme: String,
    val host: String,
    val port: Int,
    val rawPath: String,
    val rawQuery: String?,
)

object UrlSanitizer {

    // RFC 3986 ASCII URL characters only so glued CJK text/punctuation is never captured
    private val URL_REGEX = Regex(
        pattern = """https?://[A-Za-z0-9\-._~:/?#\[\]@!$&*+,;=%]+""",
        option = RegexOption.IGNORE_CASE
    )

    private val BARE_BV_REGEX = Regex(
        pattern = """\b(BV[0-9A-Za-z]{10})\b"""
    )

    private val TOLERANT_URL_REGEX = Regex(
        pattern = """^(https?)://(?:[^/@\s]+@)?(\[[0-9A-Fa-f:.]+\]|[^/:?#\s]+)(?::(\d+))?(/[^?#\s]*)?(?:\?([^#\s]*))?(?:#.*)?$""",
        option = RegexOption.IGNORE_CASE
    )

    private val TRAILING_PUNCTUATION = setOf(
        '.', ',', '!', '?', ';', ':', ')', ']', '}', '"', '\'',
        '，', '。', '！', '？', '；', '：', '）', '】', '》', '」', '』', '、'
    )

    // Safe to strip across all domains (including UNKNOWN)
    private val UNIVERSAL_TRACKING_PARAMS = setOf(
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
    )

    // Platform-specific tracking params (scoped so generic UNKNOWN URLs don't lose s/t/mid)
    private val PLATFORM_TRACKING_PARAMS: Map<Platform, Set<String>> = mapOf(
        Platform.BILIBILI to setOf(
            "spm_id_from",
            "from_spmid",
            "vd_source",
            "buvid",
            "is_story_h5",
            "mid",
            "plat_id",
            "share_from",
            "share_medium",
            "share_plat",
            "share_session_id",
            "share_source",
            "share_tag",
            "timestamp",
            "unique_k",
            "up_id",
            "bbid",
            "ts",
            "t",
            "s",
            "si",
            "feature",
        ),
        Platform.DOUYIN to setOf(
            "u_code",
            "did",
            "iid",
            "with_sec_did",
            "enter_from",
            "previous_page",
            "extra_params",
            "from_ssr",
            "share_token",
            "sec_uid",
            "timestamp",
            "ts",
            "mid",
            "feature",
            "share_from",
            "share_medium",
            "share_plat",
            "share_session_id",
            "share_source",
            "share_tag",
            "s",
            "t",
        ),
        Platform.X to setOf(
            "s",
            "t",
            "cxt",
            "ref_src",
            "ref_url",
            "si",
        ),
        Platform.INSTAGRAM to setOf(
            "igsh",
            "igshid",
            "si",
        ),
        Platform.YOUTUBE to setOf(
            "si",
            "feature",
            "pp",
            "ab_channel",
            "app",
            "embeds_referring_euri",
            "source_ve_path",
            "cbrd",
            "ucbcb",
        ),
        Platform.UNKNOWN to emptySet(),
    )

    private val PLATFORM_PRESERVED_PARAMS: Map<Platform, Set<String>> = mapOf(
        Platform.BILIBILI to setOf("p", "bvid", "aid", "cid"),
        Platform.DOUYIN to setOf("modal_id", "item_ids"),
        Platform.YOUTUBE to setOf("v", "list"),
        Platform.INSTAGRAM to setOf("img_index"),
        Platform.X to emptySet(),
    )

    fun extractAndSanitize(rawText: String?): SanitizedLink? {
        if (rawText.isNullOrBlank()) return null

        val matches = URL_REGEX.findAll(rawText)
            .map { cleanTrailing(it.value) }
            .filter { it.isNotBlank() && isSafeExternalUrl(it) }
            .toList()

        // 1. Prefer the first safe URL mapping to a supported platform
        val supportedMatch = matches.firstOrNull { detectPlatform(it) != Platform.UNKNOWN }
        if (supportedMatch != null) {
            return buildSanitizedLink(supportedMatch)
        }

        // 2. Fallback: detect bare Bilibili BV IDs even if an unrelated URL appeared in text
        val bvMatch = BARE_BV_REGEX.find(rawText)
        if (bvMatch != null) {
            val bvid = bvMatch.groupValues[1]
            val url = "https://www.bilibili.com/video/$bvid"
            return SanitizedLink(
                cleanUrl = url,
                platform = Platform.BILIBILI,
                rawUrl = bvid,
            )
        }

        // 3. Otherwise fall back to the first safe UNKNOWN URL
        val firstSafe = matches.firstOrNull() ?: return null
        return buildSanitizedLink(firstSafe)
    }

    private fun buildSanitizedLink(rawUrl: String): SanitizedLink {
        val normalizedUrl = normalizeHostAliases(rawUrl)
        val platform = detectPlatform(normalizedUrl)
        val cleaned = stripTrackingParameters(normalizedUrl, platform)
        return SanitizedLink(
            cleanUrl = cleaned,
            platform = platform,
            rawUrl = rawUrl,
        )
    }

    fun detectPlatform(url: String): Platform {
        val host = parseUrlParts(url)?.host?.trimEnd('.')?.lowercase() ?: return Platform.UNKNOWN
        return when {
            host == "douyin.com" ||
                host.endsWith(".douyin.com") ||
                host == "iesdouyin.com" ||
                host.endsWith(".iesdouyin.com") -> Platform.DOUYIN

            host == "bilibili.com" ||
                host.endsWith(".bilibili.com") ||
                host == "b23.tv" ||
                host.endsWith(".b23.tv") ||
                host == "bili2233.cn" ||
                host.endsWith(".bili2233.cn") -> Platform.BILIBILI

            host == "youtube.com" ||
                host.endsWith(".youtube.com") ||
                host == "youtu.be" ||
                host.endsWith(".youtu.be") ||
                host == "youtube-nocookie.com" ||
                host.endsWith(".youtube-nocookie.com") -> Platform.YOUTUBE

            host == "x.com" ||
                host.endsWith(".x.com") ||
                host == "twitter.com" ||
                host.endsWith(".twitter.com") ||
                host == "vxtwitter.com" ||
                host.endsWith(".vxtwitter.com") ||
                host == "fxtwitter.com" ||
                host.endsWith(".fxtwitter.com") ||
                host == "fixupx.com" ||
                host.endsWith(".fixupx.com") ||
                host == "t.co" -> Platform.X

            host == "instagram.com" ||
                host.endsWith(".instagram.com") ||
                host == "instagr.am" ||
                host == "ddinstagram.com" ||
                host.endsWith(".ddinstagram.com") -> Platform.INSTAGRAM

            else -> Platform.UNKNOWN
        }
    }

    fun isSafeExternalUrl(url: String): Boolean {
        val trimmed = url.trim()
        if (trimmed.isEmpty() || trimmed.any { it.isWhitespace() || it.code < 0x20 || it.code == 0x7F }) {
            return false
        }
        val parts = parseUrlParts(trimmed) ?: return false
        if (parts.scheme != "http" && parts.scheme != "https") return false
        if (parts.port != -1 && parts.port !in 1..65535) return false

        val rawHost = parts.host.trim()
        if (rawHost.isEmpty()) return false
        val host = rawHost.removePrefix("[").removeSuffix("]").trimEnd('.').lowercase()
        if (host.isEmpty()) return false

        if (
            host == "localhost" ||
            host.endsWith(".localhost") ||
            host.endsWith(".local") ||
            host.endsWith(".internal") ||
            host.endsWith(".home.arpa")
        ) {
            return false
        }

        // Check IPv6 literal
        if (rawHost.startsWith("[") || host.contains(':')) {
            return isPublicIpv6(host)
        }

        // Check IPv4 (standard dotted, shorthand, octal, hex, or decimal integer)
        val ipv4 = parseIpv4Address(host)
        if (ipv4 != null) {
            return isPublicIpv4(ipv4)
        }

        return true
    }

    private fun parseIpv4Address(host: String): IntArray? {
        val labels = host.split('.')
        if (labels.isEmpty() || labels.size > 4) return null

        val numericParts = LongArray(labels.size)
        for (i in labels.indices) {
            val part = labels[i]
            if (part.isEmpty()) return null
            val parsed = when {
                part.startsWith("0x") -> part.substring(2).takeIf { it.isNotEmpty() }?.toLongOrNull(16)
                part.length > 1 && part.startsWith("0") && part.all { it in '0'..'7' } -> part.toLongOrNull(8)
                part.all { it in '0'..'9' } -> part.toLongOrNull(10)
                else -> null
            } ?: return null
            if (parsed < 0L) return null
            numericParts[i] = parsed
        }

        val combined: Long = when (numericParts.size) {
            1 -> {
                if (numericParts[0] > 0xFFFFFFFFL) return null
                numericParts[0]
            }
            2 -> {
                if (numericParts[0] > 0xFFL || numericParts[1] > 0xFFFFFFL) return null
                (numericParts[0] shl 24) or numericParts[1]
            }
            3 -> {
                if (numericParts[0] > 0xFFL || numericParts[1] > 0xFFL || numericParts[2] > 0xFFFFL) return null
                (numericParts[0] shl 24) or (numericParts[1] shl 16) or numericParts[2]
            }
            else -> {
                if (numericParts.any { it > 0xFFL }) return null
                (numericParts[0] shl 24) or
                    (numericParts[1] shl 16) or
                    (numericParts[2] shl 8) or
                    numericParts[3]
            }
        }

        return intArrayOf(
            ((combined shr 24) and 0xFF).toInt(),
            ((combined shr 16) and 0xFF).toInt(),
            ((combined shr 8) and 0xFF).toInt(),
            (combined and 0xFF).toInt(),
        )
    }

    private fun isPublicIpv4(octets: IntArray): Boolean {
        val a = octets[0]
        val b = octets[1]
        return when {
            a == 0 -> false // 0.0.0.0/8 unspecified
            a == 10 -> false // 10.0.0.0/8 RFC1918
            a == 100 && b in 64..127 -> false // 100.64.0.0/10 CGNAT
            a == 127 -> false // 127.0.0.0/8 loopback
            a == 169 && b == 254 -> false // 169.254.0.0/16 link-local / cloud metadata
            a == 172 && b in 16..31 -> false // 172.16.0.0/12 RFC1918
            a == 192 && b == 168 -> false // 192.168.0.0/16 RFC1918
            a == 192 && b == 0 && octets[2] in setOf(0, 2) -> false // IETF / TEST-NET-1
            a == 198 && b in 18..19 -> false // benchmarking
            a >= 224 -> false // multicast (224-239) and reserved (240-255)
            else -> true
        }
    }

    private fun isPublicIpv6(rawIpv6: String): Boolean {
        val clean = rawIpv6.substringBefore('%').lowercase()
        val bytes = parseIpv6Bytes(clean) ?: return false

        val allZero = bytes.all { it == 0 }
        if (allZero) return false // :: unspecified

        val isLoopback = bytes.take(15).all { it == 0 } && bytes[15] == 1
        if (isLoopback) return false // ::1

        // IPv4-mapped IPv6 ::ffff:a.b.c.d
        val isIpv4Mapped = bytes.take(10).all { it == 0 } && bytes[10] == 0xFF && bytes[11] == 0xFF
        if (isIpv4Mapped) {
            return isPublicIpv4(intArrayOf(bytes[12], bytes[13], bytes[14], bytes[15]))
        }

        val firstByte = bytes[0]
        val secondByte = bytes[1]
        if ((firstByte and 0xFE) == 0xFC) return false // fc00::/7 unique local
        if (firstByte == 0xFE && (secondByte and 0xC0) == 0x80) return false // fe80::/10 link-local
        if (firstByte == 0xFF) return false // ff00::/8 multicast

        return true
    }

    private fun parseIpv6Bytes(input: String): IntArray? {
        if (input.isEmpty()) return null
        val doubleColonCount = input.windowed(2).count { it == "::" }
        if (doubleColonCount > 1) return null

        // Handle embedded IPv4 tail like ::ffff:127.0.0.1
        val normalized = if (input.contains('.')) {
            val lastColon = input.lastIndexOf(':')
            if (lastColon < 0) return null
            val v4 = parseIpv4Address(input.substring(lastColon + 1)) ?: return null
            val high = ((v4[0] shl 8) or v4[1]).toString(16)
            val low = ((v4[2] shl 8) or v4[3]).toString(16)
            input.substring(0, lastColon + 1) + "$high:$low"
        } else {
            input
        }

        val groups = mutableListOf<Int>()
        if (normalized.contains("::")) {
            val sides = normalized.split("::")
            val left = if (sides[0].isEmpty()) emptyList() else sides[0].split(':')
            val right = if (sides[1].isEmpty()) emptyList() else sides[1].split(':')
            val missing = 8 - (left.size + right.size)
            if (missing < 1) return null
            for (g in left) {
                groups.add(g.toIntOrNull(16)?.takeIf { it in 0..0xFFFF } ?: return null)
            }
            repeat(missing) { groups.add(0) }
            for (g in right) {
                groups.add(g.toIntOrNull(16)?.takeIf { it in 0..0xFFFF } ?: return null)
            }
        } else {
            val parts = normalized.split(':')
            if (parts.size != 8) return null
            for (g in parts) {
                groups.add(g.toIntOrNull(16)?.takeIf { it in 0..0xFFFF } ?: return null)
            }
        }
        if (groups.size != 8) return null

        val out = IntArray(16)
        for (i in 0 until 8) {
            out[i * 2] = (groups[i] shr 8) and 0xFF
            out[i * 2 + 1] = groups[i] and 0xFF
        }
        return out
    }

    private fun normalizeHostAliases(url: String): String {
        val parts = parseUrlParts(url) ?: return url
        val normalizedHost = when (parts.host.lowercase()) {
            "vxtwitter.com",
            "www.vxtwitter.com",
            "fxtwitter.com",
            "www.fxtwitter.com",
            "fixupx.com",
            "www.fixupx.com",
            "mobile.twitter.com" -> "x.com"

            "ddinstagram.com",
            "www.ddinstagram.com" -> "www.instagram.com"

            "m.youtube.com" -> "www.youtube.com"

            else -> return url
        }
        return assembleUrl(parts.copy(host = normalizedHost))
    }

    private fun stripTrackingParameters(url: String, platform: Platform): String {
        val parts = parseUrlParts(url) ?: return url
        val rawQuery = parts.rawQuery
        val preservedForPlatform = PLATFORM_PRESERVED_PARAMS[platform].orEmpty()
        val platformTracking = PLATFORM_TRACKING_PARAMS[platform].orEmpty()

        val filteredQuery = if (rawQuery.isNullOrBlank()) {
            null
        } else {
            val kept = rawQuery.split("&")
                .filter { it.isNotBlank() }
                .filter { pair ->
                    val key = pair.substringBefore("=").lowercase()
                    when {
                        key in preservedForPlatform -> true
                        key in UNIVERSAL_TRACKING_PARAMS || key.startsWith("utm_") -> false
                        key in platformTracking -> false
                        else -> platform != Platform.X && platform != Platform.INSTAGRAM
                    }
                }
            if (kept.isEmpty()) null else kept.joinToString("&")
        }

        val cleanedPath = parts.rawPath.let { rawPath ->
            if (rawPath.length > 1 && rawPath.endsWith("/") && platform != Platform.DOUYIN) {
                rawPath.trimEnd('/')
            } else {
                rawPath
            }
        }
        return assembleUrl(parts.copy(rawPath = cleanedPath, rawQuery = filteredQuery))
    }

    private fun assembleUrl(parts: ParsedUrlParts): String {
        val port = if (
            parts.port != -1 &&
            !((parts.scheme == "http" && parts.port == 80) || (parts.scheme == "https" && parts.port == 443))
        ) {
            ":${parts.port}"
        } else {
            ""
        }
        return buildString {
            append(parts.scheme).append("://").append(parts.host).append(port).append(parts.rawPath)
            if (!parts.rawQuery.isNullOrBlank()) {
                append('?').append(parts.rawQuery)
            }
        }
    }

    private fun parseUrlParts(url: String): ParsedUrlParts? {
        val uri = runCatching { URI(url) }.getOrNull()
        if (uri != null && !uri.scheme.isNullOrBlank() && !uri.host.isNullOrBlank()) {
            return ParsedUrlParts(
                scheme = uri.scheme.lowercase(),
                host = uri.host,
                port = uri.port,
                rawPath = uri.rawPath.orEmpty(),
                rawQuery = uri.rawQuery,
            )
        }
        val match = TOLERANT_URL_REGEX.matchEntire(url) ?: return null
        val scheme = match.groupValues[1].lowercase()
        val host = match.groupValues[2]
        val portStr = match.groupValues[3]
        val port = if (portStr.isEmpty()) -1 else portStr.toIntOrNull() ?: return null
        val rawPath = match.groupValues[4]
        val rawQuery = match.groupValues[5].takeIf { match.groups[5] != null }
        return ParsedUrlParts(
            scheme = scheme,
            host = host,
            port = port,
            rawPath = rawPath,
            rawQuery = rawQuery,
        )
    }

    private fun cleanTrailing(raw: String): String {
        var result = raw.trim()
        while (result.isNotEmpty() && result.last() in TRAILING_PUNCTUATION) {
            if (result.last() == ']' && result.count { it == '[' } >= result.count { it == ']' }) {
                break
            }
            result = result.dropLast(1)
        }
        return result
    }
}
