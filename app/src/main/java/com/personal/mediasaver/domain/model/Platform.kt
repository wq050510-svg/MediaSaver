package com.personal.mediasaver.domain.model

enum class Platform(
    val key: String,
    val displayName: String,
    val shortName: String,
    val defaultOverseasProxy: Boolean,
) {
    DOUYIN(
        key = "douyin",
        displayName = "抖音",
        shortName = "抖音",
        defaultOverseasProxy = false,
    ),
    BILIBILI(
        key = "bilibili",
        displayName = "B站",
        shortName = "B站",
        defaultOverseasProxy = false,
    ),
    YOUTUBE(
        key = "youtube",
        displayName = "YouTube",
        shortName = "YouTube",
        defaultOverseasProxy = true,
    ),
    X(
        key = "x",
        displayName = "X (Twitter)",
        shortName = "X",
        defaultOverseasProxy = true,
    ),
    INSTAGRAM(
        key = "instagram",
        displayName = "Instagram",
        shortName = "Instagram",
        defaultOverseasProxy = true,
    ),
    UNKNOWN(
        key = "unknown",
        displayName = "未知平台",
        shortName = "未知",
        defaultOverseasProxy = false,
    );

    companion object {
        val supportedPlatforms: List<Platform> = listOf(DOUYIN, BILIBILI, YOUTUBE, X, INSTAGRAM)

        fun fromKey(value: String?): Platform {
            if (value.isNullOrBlank()) return UNKNOWN
            val normalized = value.trim().lowercase()
            return entries.firstOrNull {
                it.key == normalized || it.name.lowercase() == normalized
            } ?: UNKNOWN
        }
    }
}
