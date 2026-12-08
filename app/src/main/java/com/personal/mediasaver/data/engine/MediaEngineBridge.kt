package com.personal.mediasaver.data.engine

import android.content.Context
import androidx.annotation.Keep
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.personal.mediasaver.data.local.SettingsDataStore
import com.personal.mediasaver.domain.model.DownloadEngineResult
import com.personal.mediasaver.domain.model.EngineHealth
import com.personal.mediasaver.domain.model.ParsedMedia
import com.personal.mediasaver.domain.model.Platform
import com.personal.mediasaver.domain.sanitizer.ErrorSanitizer
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

@Keep
interface PyProgressCallback {
    fun onProgress(percent: Int)
}

@Keep
interface PyCancelToken {
    fun isCancelled(): Boolean
}

class MediaEngineBridge(
    private val context: Context,
    private val settingsDataStore: SettingsDataStore,
) {
    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        coerceInputValues = true
    }

    private fun ensurePython(): Python = synchronized(pythonLock) {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(context.applicationContext))
        }
        Python.getInstance()
    }

    fun prewarmPython() {
        ensurePython()
    }

    /**
     * Strictly resolves libffmpeg.so from nativeLibraryDir (Android 10+ W^X compliant).
     * Never checks or executes binaries under filesDir or cacheDir.
     */
    fun getFfmpegBinaryPath(): String? {
        val nativeDir = context.applicationInfo.nativeLibraryDir ?: return null
        val ffmpegFile = File(nativeDir, "libffmpeg.so")
        return if (ffmpegFile.exists() && ffmpegFile.isFile && ffmpegFile.canExecute()) {
            ffmpegFile.absolutePath
        } else {
            null
        }
    }

    suspend fun checkHealth(): EngineHealth = withContext(Dispatchers.IO) {
        val ffmpegPath = getFfmpegBinaryPath().orEmpty()
        try {
            val router = ensurePython().getModule("router")
            val rawJson = router.callAttr("health_check", ffmpegPath).toString()
            json.decodeFromString<EngineHealth>(rawJson)
        } catch (ce: CancellationException) {
            throw ce
        } catch (err: Throwable) {
            EngineHealth(
                status = "error",
                ffmpegAvailable = ffmpegPath.isNotBlank(),
                ffmpegPath = ffmpegPath,
                errorMessage = ErrorSanitizer.redact(err.stackTraceToString()),
            )
        }
    }

    suspend fun parseUrl(
        url: String,
        platform: Platform,
    ): ParsedMedia = withContext(Dispatchers.IO) {
        val proxySettings = settingsDataStore.getProxySettings()
        val proxyUrl = proxySettings.resolveProxyFor(platform).orEmpty()
        val ffmpegPath = getFfmpegBinaryPath().orEmpty()

        val cancelled = AtomicBoolean(false)
        val completionHandle = coroutineContext[Job]?.invokeOnCompletion { cause ->
            if (cause is CancellationException) {
                cancelled.set(true)
            }
        }
        val cancelToken = object : PyCancelToken {
            override fun isCancelled(): Boolean = cancelled.get()
        }

        try {
            val router = ensurePython().getModule("router")
            val rawJson = router.callAttr(
                "parse",
                url,
                platform.name,
                "",
                proxyUrl,
                ffmpegPath,
                cancelToken,
            ).toString()
            val parsed = json.decodeFromString<ParsedMedia>(rawJson)
            if (parsed.errorMessage.isNotBlank()) {
                parsed.copy(errorMessage = ErrorSanitizer.redact(parsed.errorMessage))
            } else {
                parsed
            }
        } catch (ce: CancellationException) {
            cancelled.set(true)
            throw ce
        } catch (err: Throwable) {
            ParsedMedia(
                status = "error",
                platform = platform.name,
                errorMessage = ErrorSanitizer.redact(
                    "Python 解析异常: ${err.message}\n${err.stackTraceToString()}"
                ),
            )
        } finally {
            completionHandle?.dispose()
        }
    }

    suspend fun downloadMedia(
        url: String,
        platform: Platform,
        outputDir: File,
        formatId: String? = null,
        selectedIndices: List<Int>? = null,
        cancelToken: PyCancelToken? = null,
        onProgress: (Int) -> Unit = {},
    ): DownloadEngineResult = withContext(Dispatchers.IO) {
        val proxySettings = settingsDataStore.getProxySettings()
        val proxyUrl = proxySettings.resolveProxyFor(platform).orEmpty()
        val ffmpegPath = getFfmpegBinaryPath().orEmpty()
        val indicesJson = if (!selectedIndices.isNullOrEmpty()) {
            json.encodeToString(selectedIndices)
        } else {
            ""
        }

        val callback = object : PyProgressCallback {
            override fun onProgress(percent: Int) {
                onProgress(percent)
            }
        }

        val jobCancelled = AtomicBoolean(false)
        val completionHandle = coroutineContext[Job]?.invokeOnCompletion { cause ->
            if (cause is CancellationException) {
                jobCancelled.set(true)
            }
        }
        val combinedCancelToken = object : PyCancelToken {
            override fun isCancelled(): Boolean =
                jobCancelled.get() || (cancelToken?.isCancelled() == true)
        }

        try {
            outputDir.mkdirs()
            val router = ensurePython().getModule("router")
            val rawJson = router.callAttr(
                "download",
                url,
                outputDir.absolutePath,
                platform.name,
                "",
                proxyUrl,
                ffmpegPath,
                formatId.orEmpty(),
                indicesJson,
                callback,
                combinedCancelToken,
            ).toString()
            val result = json.decodeFromString<DownloadEngineResult>(rawJson)
            if (result.errorMessage.isNotBlank()) {
                result.copy(errorMessage = ErrorSanitizer.redact(result.errorMessage))
            } else {
                result
            }
        } catch (ce: CancellationException) {
            jobCancelled.set(true)
            throw ce
        } catch (err: Throwable) {
            DownloadEngineResult(
                status = "error",
                platform = platform.name,
                errorMessage = ErrorSanitizer.redact(
                    "Python 下载异常: ${err.message}\n${err.stackTraceToString()}"
                ),
            )
        } finally {
            completionHandle?.dispose()
        }
    }

    companion object {
        private val pythonLock = Any()
    }
}
