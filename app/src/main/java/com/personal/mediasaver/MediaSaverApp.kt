package com.personal.mediasaver

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import androidx.work.WorkManager
import coil.ImageLoader
import coil.ImageLoaderFactory
import com.personal.mediasaver.data.engine.MediaEngineBridge
import com.personal.mediasaver.data.engine.MediaStoreExporter
import com.personal.mediasaver.data.local.CookieStore
import com.personal.mediasaver.data.local.DownloadHistoryDao
import com.personal.mediasaver.data.local.MediaSaverDatabase
import com.personal.mediasaver.data.local.SettingsDataStore
import com.personal.mediasaver.domain.model.ProxySettings
import com.personal.mediasaver.worker.DownloadWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import okhttp3.Authenticator
import okhttp3.Credentials
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import java.io.File
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.ProxySelector
import java.net.SocketAddress
import java.net.URI
import java.net.URLDecoder
import java.util.concurrent.TimeUnit

class AppContainer(application: Application) {
    val database: MediaSaverDatabase = MediaSaverDatabase.getInstance(application)
    val downloadHistoryDao: DownloadHistoryDao = database.downloadHistoryDao()
    val settingsDataStore: SettingsDataStore = SettingsDataStore(application)
    val cookieStore: CookieStore = CookieStore(application)
    val engineBridge: MediaEngineBridge = MediaEngineBridge(
        context = application,
        settingsDataStore = settingsDataStore,
        cookieStore = cookieStore,
    )
    val mediaStoreExporter: MediaStoreExporter = MediaStoreExporter(application)
}

class MediaSaverApp : Application(), ImageLoaderFactory {

    lateinit var container: AppContainer
        private set

    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    @Volatile
    private var liveProxySettings: ProxySettings = ProxySettings()

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
        createNotificationChannels()

        // Observe live proxy settings for Coil OkHttpClient without blocking the main thread
        appScope.launch {
            runCatching {
                liveProxySettings = container.settingsDataStore.getProxySettings()
            }
            container.settingsDataStore.proxySettingsFlow.collect { updated ->
                liveProxySettings = updated
            }
        }

        // Pre-warm Chaquopy Python runtime asynchronously off the main thread
        appScope.launch {
            runCatching { container.engineBridge.prewarmPython() }
        }

        // Reconcile orphaned Room tasks and temp cache directories off the main thread
        appScope.launch {
            reconcileOrphanedTasks()
        }
    }

    override fun newImageLoader(): ImageLoader {
        val okHttpClient = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .proxySelector(createDynamicProxySelector())
            .proxyAuthenticator(createDynamicProxyAuthenticator())
            .addInterceptor(createMediaHeaderInterceptor())
            .build()

        return ImageLoader.Builder(this)
            .okHttpClient(okHttpClient)
            .crossfade(true)
            .build()
    }

    private fun createDynamicProxySelector(): ProxySelector = object : ProxySelector() {
        override fun select(uri: URI?): List<Proxy> {
            val host = uri?.host?.lowercase() ?: return listOf(Proxy.NO_PROXY)
            val settings = liveProxySettings
            if (!settings.enabled || !ProxySettings.isValidProxyUrl(settings.proxyUrl)) {
                return listOf(Proxy.NO_PROXY)
            }
            if (settings.onlyOverseas && !isOverseasImageHost(host)) {
                return listOf(Proxy.NO_PROXY)
            }
            val proxyUri = runCatching { URI(settings.proxyUrl.trim()) }.getOrNull()
                ?: return listOf(Proxy.NO_PROXY)
            val proxyHost = proxyUri.host?.removePrefix("[")?.removeSuffix("]")
                ?: return listOf(Proxy.NO_PROXY)
            val proxyPort = proxyUri.port
            if (proxyPort !in 1..65535) return listOf(Proxy.NO_PROXY)

            val proxyType = when (proxyUri.scheme?.lowercase()) {
                "socks5", "socks5h" -> Proxy.Type.SOCKS
                else -> Proxy.Type.HTTP
            }
            return listOf(Proxy(proxyType, InetSocketAddress.createUnresolved(proxyHost, proxyPort)))
        }

        override fun connectFailed(uri: URI?, sa: SocketAddress?, ioe: IOException?) {
            // Let OkHttp report the error cleanly
        }
    }

    private fun createDynamicProxyAuthenticator(): Authenticator = Authenticator { _, response ->
        if (response.request.header("Proxy-Authorization") != null) {
            return@Authenticator null
        }
        val settings = liveProxySettings
        if (!settings.enabled || !ProxySettings.isValidProxyUrl(settings.proxyUrl)) {
            return@Authenticator null
        }
        val proxyUri = runCatching { URI(settings.proxyUrl.trim()) }.getOrNull() ?: return@Authenticator null
        val userInfo = proxyUri.rawUserInfo ?: return@Authenticator null
        val user = runCatching { URLDecoder.decode(userInfo.substringBefore(':'), "UTF-8") }.getOrDefault("")
        val pass = if (userInfo.contains(':')) {
            runCatching { URLDecoder.decode(userInfo.substringAfter(':'), "UTF-8") }.getOrDefault("")
        } else {
            ""
        }
        response.request.newBuilder()
            .header("Proxy-Authorization", Credentials.basic(user, pass))
            .build()
    }

    private fun createMediaHeaderInterceptor(): Interceptor = Interceptor { chain ->
        val original = chain.request()
        val host = original.url.host.lowercase()
        val builder = original.newBuilder()
            .header("User-Agent", COIL_MOBILE_UA)

        val referer = when {
            host == "hdslb.com" || host.endsWith(".hdslb.com") ||
                host == "bilibili.com" || host.endsWith(".bilibili.com") -> "https://www.bilibili.com/"
            host == "douyinpic.com" || host.endsWith(".douyinpic.com") ||
                host == "douyin.com" || host.endsWith(".douyin.com") ||
                host == "byteimg.com" || host.endsWith(".byteimg.com") ||
                host == "ibytedtos.com" || host.endsWith(".ibytedtos.com") -> "https://www.douyin.com/"
            host == "cdninstagram.com" || host.endsWith(".cdninstagram.com") ||
                host == "fbcdn.net" || host.endsWith(".fbcdn.net") ||
                host == "instagram.com" || host.endsWith(".instagram.com") -> "https://www.instagram.com/"
            host == "twimg.com" || host.endsWith(".twimg.com") ||
                host == "twitter.com" || host.endsWith(".twitter.com") ||
                host == "x.com" || host.endsWith(".x.com") -> "https://x.com/"
            host == "ytimg.com" || host.endsWith(".ytimg.com") ||
                host == "ggpht.com" || host.endsWith(".ggpht.com") ||
                host == "youtube.com" || host.endsWith(".youtube.com") -> "https://www.youtube.com/"
            else -> null
        }
        if (referer != null && original.header("Referer") == null) {
            builder.header("Referer", referer)
        }
        chain.proceed(builder.build())
    }

    private suspend fun reconcileOrphanedTasks() {
        runCatching {
            val activeTaskIds = mutableSetOf<String>()
            val workInfos = WorkManager.getInstance(this)
                .getWorkInfosByTag(DownloadWorker.TAG_ALL_DOWNLOADS)
                .get()

            for (info in workInfos) {
                if (!info.state.isFinished) {
                    info.tags
                        .firstOrNull { it.startsWith(DownloadWorker.TASK_TAG_PREFIX) }
                        ?.removePrefix(DownloadWorker.TASK_TAG_PREFIX)
                        ?.takeIf { it.isNotBlank() }
                        ?.let { activeTaskIds.add(it) }
                }
            }

            // Mark orphaned Room rows that have no active WorkManager job as FAILED
            val inProgress = container.downloadHistoryDao.getInProgressTasks()
            for (entity in inProgress) {
                val isActive = entity.taskId in activeTaskIds ||
                    WorkManager.getInstance(this)
                        .getWorkInfosByTag(DownloadWorker.taskTag(entity.taskId))
                        .get()
                        .any { !it.state.isFinished }
                if (isActive) {
                    activeTaskIds.add(entity.taskId)
                } else {
                    container.downloadHistoryDao.markFailed(
                        taskId = entity.taskId,
                        errorLog = "应用上次异常退出，后台下载未能完成，请点击重试。",
                    )
                }
            }

            // Clean up orphaned temp download directories
            val downloadsRoot = File(cacheDir, "downloads")
            if (downloadsRoot.exists() && downloadsRoot.isDirectory) {
                downloadsRoot.listFiles()?.forEach { child ->
                    if (child.name !in activeTaskIds) {
                        container.mediaStoreExporter.cleanupTempDir(child)
                    }
                }
            }
        }
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val manager = getSystemService(NotificationManager::class.java) ?: return
            val channel = NotificationChannel(
                DownloadWorker.NOTIFICATION_CHANNEL_ID,
                getString(R.string.notification_channel_downloads_name),
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = getString(R.string.notification_channel_downloads_desc)
                setShowBadge(false)
            }
            manager.createNotificationChannel(channel)
        }
    }

    companion object {
        private const val COIL_MOBILE_UA =
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 " +
                "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"

        private val OVERSEAS_IMAGE_DOMAINS = listOf(
            "twimg.com",
            "x.com",
            "twitter.com",
            "t.co",
            "cdninstagram.com",
            "instagram.com",
            "instagr.am",
            "fbcdn.net",
            "ytimg.com",
            "ggpht.com",
            "youtube.com",
            "youtu.be",
            "googleusercontent.com",
        )

        internal fun isOverseasImageHost(host: String): Boolean {
            val normalized = host.trimEnd('.').lowercase()
            return OVERSEAS_IMAGE_DOMAINS.any { domain ->
                normalized == domain || normalized.endsWith(".$domain")
            }
        }
    }
}
