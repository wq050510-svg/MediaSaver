package com.personal.mediasaver.data.engine

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.core.content.FileProvider
import com.personal.mediasaver.domain.model.DownloadedFileInfo
import com.personal.mediasaver.domain.model.MediaItemType
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class ExportedMediaItem(
    val uri: Uri,
    val mimeType: String,
    val type: MediaItemType,
)

class MediaStoreExporter(private val context: Context) {

    suspend fun exportFiles(
        files: List<DownloadedFileInfo>,
        titleHint: String,
        platformKey: String,
        expectedRootDir: File,
        uniqueToken: String = "",
    ): List<ExportedMediaItem> = withContext(Dispatchers.IO) {
        val exported = mutableListOf<ExportedMediaItem>()
        val canonicalRoot = runCatching { expectedRootDir.canonicalFile }.getOrNull() ?: return@withContext exported
        val safeBase = sanitizeFilename(titleHint).ifBlank { "media_$platformKey" }
        val timestamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val tokenPart = uniqueToken.filter { it.isLetterOrDigit() }.take(6).let {
            if (it.isNotEmpty()) "_$it" else ""
        }

        files.forEachIndexed { index, info ->
            val source = File(info.path)
            val canonicalSource = runCatching { source.canonicalFile }.getOrNull() ?: return@forEachIndexed
            if (!isWithinDirectory(canonicalRoot, canonicalSource)) return@forEachIndexed
            if (!canonicalSource.exists() || !canonicalSource.isFile || canonicalSource.length() == 0L) {
                return@forEachIndexed
            }

            val rawExt = canonicalSource.extension.lowercase(Locale.US)
            val ext = rawExt.takeIf { EXT_ALLOWLIST_REGEX.matches(it) } ?: when (info.itemType) {
                MediaItemType.VIDEO -> "mp4"
                MediaItemType.IMAGE -> "jpg"
                MediaItemType.AUDIO -> "m4a"
            }
            val indexSuffix = if (files.size > 1) "_${index + 1}" else ""
            val displayName = "${safeBase}_${timestamp}${tokenPart}${indexSuffix}.$ext"
            val mimeType = info.mimeType.ifBlank { defaultMimeType(info.itemType, ext) }

            val uri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                exportViaScopedMediaStore(canonicalSource, displayName, mimeType, info.itemType)
            } else {
                exportViaLegacyPublicDir(canonicalSource, displayName, mimeType, info.itemType)
            }
            if (uri != null) {
                exported.add(ExportedMediaItem(uri = uri, mimeType = mimeType, type = info.itemType))
            }
        }
        exported
    }

    private fun exportViaScopedMediaStore(
        source: File,
        displayName: String,
        mimeType: String,
        type: MediaItemType,
    ): Uri? {
        val (collectionUri, relativePath) = when (type) {
            MediaItemType.VIDEO -> MediaStore.Video.Media.EXTERNAL_CONTENT_URI to "${Environment.DIRECTORY_MOVIES}/MediaSaver"
            MediaItemType.IMAGE -> MediaStore.Images.Media.EXTERNAL_CONTENT_URI to "${Environment.DIRECTORY_PICTURES}/MediaSaver"
            MediaItemType.AUDIO -> MediaStore.Audio.Media.EXTERNAL_CONTENT_URI to "${Environment.DIRECTORY_MUSIC}/MediaSaver"
        }

        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, displayName)
            put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
            put(MediaStore.MediaColumns.RELATIVE_PATH, relativePath)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }

        val resolver = context.contentResolver
        val itemUri = resolver.insert(collectionUri, values) ?: return null
        return try {
            resolver.openOutputStream(itemUri)?.use { out ->
                source.inputStream().use { input -> input.copyTo(out) }
            } ?: error("无法打开系统相册写入流: $itemUri")

            val publishValues = ContentValues().apply {
                put(MediaStore.MediaColumns.IS_PENDING, 0)
            }
            resolver.update(itemUri, publishValues, null, null)
            itemUri
        } catch (err: Throwable) {
            runCatching { resolver.delete(itemUri, null, null) }
            throw err
        }
    }

    @Suppress("DEPRECATION")
    private fun exportViaLegacyPublicDir(
        source: File,
        displayName: String,
        mimeType: String,
        type: MediaItemType,
    ): Uri? {
        val rootDirType = when (type) {
            MediaItemType.VIDEO -> Environment.DIRECTORY_MOVIES
            MediaItemType.IMAGE -> Environment.DIRECTORY_PICTURES
            MediaItemType.AUDIO -> Environment.DIRECTORY_MUSIC
        }
        val targetDir = File(Environment.getExternalStoragePublicDirectory(rootDirType), "MediaSaver")
        targetDir.mkdirs()
        val targetFile = File(targetDir, displayName)
        try {
            source.inputStream().use { input ->
                targetFile.outputStream().use { out -> input.copyTo(out) }
            }
        } catch (err: Throwable) {
            runCatching { targetFile.delete() }
            throw err
        }
        MediaScannerConnection.scanFile(
            context,
            arrayOf(targetFile.absolutePath),
            arrayOf(mimeType),
            null
        )
        return FileProvider.getUriForFile(
            context,
            "${context.packageName}.fileprovider",
            targetFile,
        )
    }

    fun cleanupTempDir(dir: File) {
        runCatching {
            if (dir.exists()) {
                dir.deleteRecursively()
            }
        }
    }

    companion object {
        private val EXT_ALLOWLIST_REGEX = Regex("^[a-z0-9]{1,8}$")

        // Control chars, BiDi overrides/isolates, and zero-width markers
        private val UNSAFE_CONTROL_AND_BIDI_REGEX = Regex(
            """[\u0000-\u001F\u007F-\u009F\u061C\u200B\u200E\u200F\u202A-\u202E\u2066-\u2069\uFEFF]"""
        )
        private val ILLEGAL_FS_CHARS_REGEX = Regex("""[\\/:*?"<>|]""")

        internal fun isWithinDirectory(root: File, candidate: File): Boolean {
            val rootPath = runCatching { root.canonicalPath }.getOrNull() ?: return false
            val candidatePath = runCatching { candidate.canonicalPath }.getOrNull() ?: return false
            if (candidatePath == rootPath) return false
            val prefix = if (rootPath.endsWith(File.separator)) rootPath else rootPath + File.separator
            return candidatePath.startsWith(prefix)
        }

        internal fun sanitizeFilename(raw: String): String {
            return raw
                .replace(UNSAFE_CONTROL_AND_BIDI_REGEX, "")
                .replace(ILLEGAL_FS_CHARS_REGEX, "_")
                .trim()
                .trimStart('.')
                .trim()
                .take(48)
                .trimEnd('.', ' ')
        }

        internal fun defaultMimeType(type: MediaItemType, ext: String): String {
            val normalized = ext.lowercase(Locale.US)
            return when (type) {
                MediaItemType.VIDEO -> when (normalized) {
                    "mkv" -> "video/x-matroska"
                    "webm" -> "video/webm"
                    "mov" -> "video/quicktime"
                    "m4v" -> "video/x-m4v"
                    "flv" -> "video/x-flv"
                    "ts" -> "video/mp2t"
                    else -> "video/mp4"
                }
                MediaItemType.IMAGE -> when (normalized) {
                    "png" -> "image/png"
                    "webp" -> "image/webp"
                    "gif" -> "image/gif"
                    "heic" -> "image/heic"
                    "avif" -> "image/avif"
                    else -> "image/jpeg"
                }
                MediaItemType.AUDIO -> when (normalized) {
                    "mp3" -> "audio/mpeg"
                    "aac" -> "audio/aac"
                    "ogg" -> "audio/ogg"
                    "opus" -> "audio/opus"
                    "wav" -> "audio/wav"
                    "flac" -> "audio/flac"
                    "webm" -> "audio/webm"
                    else -> "audio/mp4"
                }
            }
        }
    }
}
