package com.personal.mediasaver.data.local

import android.content.Context
import com.personal.mediasaver.domain.model.Platform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import java.io.File

data class CookieStatus(
    val platform: Platform,
    val cookieCount: Int,
    val updatedAtMillis: Long,
) {
    val isConfigured: Boolean
        get() = cookieCount > 0
}

class CookieStore(context: Context) {

    private val cookieDir = File(context.applicationContext.filesDir, "cookies")
    private val _statusMap = MutableStateFlow<Map<Platform, CookieStatus>>(emptyMap())
    val statusFlow: Flow<Map<Platform, CookieStatus>> = _statusMap.asStateFlow()

    init {
        refreshStatuses()
    }

    fun refreshStatuses() {
        val next = mutableMapOf<Platform, CookieStatus>()
        for (platform in SUPPORTED_COOKIE_PLATFORMS) {
            val file = cookieFileFor(platform)
            if (file.exists() && file.isFile && file.length() > 0L) {
                val count = runCatching { countNetscapeEntries(file.readText(Charsets.UTF_8)) }.getOrDefault(0)
                if (count > 0) {
                    next[platform] = CookieStatus(
                        platform = platform,
                        cookieCount = count,
                        updatedAtMillis = file.lastModified(),
                    )
                }
            }
        }
        _statusMap.value = next
    }

    fun getCookieFilePath(platform: Platform): String {
        if (platform == Platform.UNKNOWN) return ""
        val file = cookieFileFor(platform)
        return if (file.exists() && file.isFile && file.length() > 0L) {
            file.absolutePath
        } else {
            ""
        }
    }

    fun hasCookies(platform: Platform): Boolean = getCookieFilePath(platform).isNotEmpty()

    suspend fun saveFromWebViewCookies(
        platform: Platform,
        domainCookies: List<Pair<String, String>>,
    ): Int = withContext(Dispatchers.IO) {
        val (netscapeText, count) = buildNetscapeCookieFile(domainCookies)
        if (count <= 0) {
            error("未获取到任何 Cookie，请先在网页中完成登录后再点击保存。")
        }
        writeAtomically(platform, netscapeText)
        refreshStatuses()
        count
    }

    suspend fun saveImportedNetscapeText(
        platform: Platform,
        rawText: String,
    ): Int = withContext(Dispatchers.IO) {
        val (normalized, count) = validateAndNormalizeNetscapeText(
            rawText = rawText,
            defaultDomain = defaultCookieDomain(platform),
        )
        if (count <= 0) {
            error("未识别到有效 Cookie（请导入浏览器导出的 Netscape 格式 cookies.txt）。")
        }
        writeAtomically(platform, normalized)
        refreshStatuses()
        count
    }

    suspend fun clearCookies(platform: Platform) = withContext(Dispatchers.IO) {
        runCatching {
            val file = cookieFileFor(platform)
            if (file.exists()) {
                file.delete()
            }
        }
        refreshStatuses()
    }

    private fun cookieFileFor(platform: Platform): File {
        if (!cookieDir.exists()) {
            cookieDir.mkdirs()
        }
        return File(cookieDir, "${platform.key}.txt")
    }

    private fun writeAtomically(platform: Platform, content: String) {
        val target = cookieFileFor(platform)
        val tmp = File(cookieDir, "${platform.key}.txt.tmp")
        tmp.writeText(content, Charsets.UTF_8)
        tmp.setReadable(false, false)
        tmp.setReadable(true, true)
        tmp.setWritable(false, false)
        tmp.setWritable(true, true)
        if (!tmp.renameTo(target)) {
            target.writeText(content, Charsets.UTF_8)
            tmp.delete()
        }
    }

    companion object {
        val SUPPORTED_COOKIE_PLATFORMS: List<Platform> = listOf(
            Platform.YOUTUBE,
            Platform.BILIBILI,
            Platform.X,
            Platform.INSTAGRAM,
        )

        private val CONTROL_CHARS_REGEX = Regex("""[\r\n\t\u0000]""")

        fun defaultCookieDomain(platform: Platform): String = when (platform) {
            Platform.YOUTUBE -> ".youtube.com"
            Platform.BILIBILI -> ".bilibili.com"
            Platform.X -> ".x.com"
            Platform.INSTAGRAM -> ".instagram.com"
            Platform.DOUYIN -> ".douyin.com"
            Platform.UNKNOWN -> ".example.com"
        }

        fun loginStartUrl(platform: Platform): String = when (platform) {
            Platform.YOUTUBE -> "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fm.youtube.com%2F"
            Platform.BILIBILI -> "https://passport.bilibili.com/h5-app/passport/login"
            Platform.X -> "https://x.com/i/flow/login"
            Platform.INSTAGRAM -> "https://www.instagram.com/accounts/login/"
            Platform.DOUYIN -> "https://www.douyin.com/"
            Platform.UNKNOWN -> "https://m.youtube.com/"
        }

        fun cookieHarvestUrls(platform: Platform): List<Pair<String, String>> = when (platform) {
            Platform.YOUTUBE -> listOf(
                "https://www.youtube.com" to ".youtube.com",
                "https://m.youtube.com" to ".youtube.com",
                "https://youtube.com" to ".youtube.com",
                "https://music.youtube.com" to ".youtube.com",
                "https://accounts.google.com" to ".google.com",
                "https://www.google.com" to ".google.com",
            )
            Platform.BILIBILI -> listOf(
                "https://www.bilibili.com" to ".bilibili.com",
                "https://m.bilibili.com" to ".bilibili.com",
                "https://api.bilibili.com" to ".bilibili.com",
            )
            Platform.X -> listOf(
                "https://x.com" to ".x.com",
                "https://twitter.com" to ".twitter.com",
            )
            Platform.INSTAGRAM -> listOf(
                "https://www.instagram.com" to ".instagram.com",
            )
            Platform.DOUYIN -> listOf(
                "https://www.douyin.com" to ".douyin.com",
            )
            Platform.UNKNOWN -> emptyList()
        }

        fun hasExpectedAuthCookie(platform: Platform, domainCookies: List<Pair<String, String>>): Boolean {
            val expectedKeys = when (platform) {
                Platform.YOUTUBE -> setOf("SID", "SAPISID", "__Secure-3PSID", "__Secure-1PSID", "LOGIN_INFO")
                Platform.BILIBILI -> setOf("SESSDATA")
                Platform.X -> setOf("auth_token")
                Platform.INSTAGRAM -> setOf("sessionid")
                Platform.DOUYIN -> setOf("sessionid", "ttwid")
                Platform.UNKNOWN -> emptySet()
            }
            if (expectedKeys.isEmpty()) return true
            val foundKeys = mutableSetOf<String>()
            for ((_, rawHeader) in domainCookies) {
                rawHeader.split(';').forEach { part ->
                    val name = part.substringBefore('=', "").trim()
                    if (name.isNotEmpty()) foundKeys.add(name)
                }
            }
            return foundKeys.any { it in expectedKeys }
        }

        internal fun buildNetscapeCookieFile(
            domainCookies: List<Pair<String, String>>,
            expiryEpochSeconds: Long = (System.currentTimeMillis() / 1000L) + 180L * 24L * 3600L,
        ): Pair<String, Int> {
            val entries = linkedMapOf<Pair<String, String>, String>()
            for ((rawDomain, rawHeader) in domainCookies) {
                val domain = rawDomain.replace(CONTROL_CHARS_REGEX, "").trim()
                if (domain.isEmpty() || rawHeader.isBlank()) continue
                val includeSubdomains = if (domain.startsWith(".")) "TRUE" else "FALSE"

                rawHeader.split(';').forEach { pair ->
                    val eqIdx = pair.indexOf('=')
                    if (eqIdx <= 0) return@forEach
                    val name = pair.substring(0, eqIdx).replace(CONTROL_CHARS_REGEX, "").trim()
                    val value = pair.substring(eqIdx + 1).replace(CONTROL_CHARS_REGEX, "").trim()
                    if (name.isEmpty()) return@forEach
                    val line = listOf(
                        domain,
                        includeSubdomains,
                        "/",
                        "TRUE",
                        expiryEpochSeconds.toString(),
                        name,
                        value,
                    ).joinToString("\t")
                    entries[domain to name] = line
                }
            }

            if (entries.isEmpty()) return "" to 0

            val body = buildString {
                appendLine("# Netscape HTTP Cookie File")
                appendLine("# Generated by MediaSaver")
                entries.values.forEach { appendLine(it) }
            }
            return body to entries.size
        }

        internal fun validateAndNormalizeNetscapeText(
            rawText: String,
            defaultDomain: String,
        ): Pair<String, Int> {
            val lines = rawText.replace("\r\n", "\n").replace('\r', '\n').lines()
            val validNetscapeLines = mutableListOf<String>()
            for (line in lines) {
                val trimmed = line.trim()
                if (trimmed.isEmpty()) continue
                if (trimmed.startsWith("#") && !trimmed.startsWith("#HttpOnly_")) continue
                val fields = trimmed.split('\t')
                if (fields.size >= 7 && fields[0].isNotBlank() && fields[5].isNotBlank()) {
                    validNetscapeLines.add(fields.take(7).joinToString("\t"))
                }
            }
            if (validNetscapeLines.isNotEmpty()) {
                val normalized = buildString {
                    appendLine("# Netscape HTTP Cookie File")
                    validNetscapeLines.forEach { appendLine(it) }
                }
                return normalized to validNetscapeLines.size
            }

            // Also support pasting a raw Cookie header line (e.g. "SID=abc; SAPISID=xyz")
            val singleLine = rawText.trim().removePrefix("Cookie:").removePrefix("cookie:").trim()
            if (singleLine.contains('=') && !singleLine.contains('\n')) {
                return buildNetscapeCookieFile(listOf(defaultDomain to singleLine))
            }

            return "" to 0
        }

        internal fun countNetscapeEntries(content: String): Int {
            var count = 0
            for (line in content.lineSequence()) {
                val trimmed = line.trim()
                if (trimmed.isEmpty()) continue
                if (trimmed.startsWith("#") && !trimmed.startsWith("#HttpOnly_")) continue
                val fields = trimmed.split('\t')
                if (fields.size >= 7 && fields[0].isNotBlank() && fields[5].isNotBlank()) {
                    count++
                }
            }
            return count
        }
    }
}
