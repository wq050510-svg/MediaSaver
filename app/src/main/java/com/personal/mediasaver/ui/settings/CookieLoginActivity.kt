package com.personal.mediasaver.ui.settings

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import com.personal.mediasaver.MediaSaverApp
import com.personal.mediasaver.data.local.CookieStore
import com.personal.mediasaver.domain.model.Platform
import com.personal.mediasaver.ui.common.MediaSaverRoot
import kotlinx.coroutines.launch

class CookieLoginActivity : ComponentActivity() {

    private var webViewRef: WebView? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)

        val platform = Platform.fromKey(intent.getStringExtra(EXTRA_PLATFORM))
            .takeIf { it != Platform.UNKNOWN } ?: Platform.YOUTUBE

        setContent {
            MediaSaverRoot(activity = this) {
                CookieLoginScreen(
                    platform = platform,
                    onWebViewCreated = { webViewRef = it },
                    onBack = { finish() },
                    onSaved = { count ->
                        Toast.makeText(
                            this,
                            "已保存 $count 条 ${platform.displayName} Cookie",
                            Toast.LENGTH_SHORT,
                        ).show()
                        setResult(RESULT_OK)
                        finish()
                    },
                )
            }
        }
    }

    override fun onDestroy() {
        webViewRef?.destroy()
        webViewRef = null
        super.onDestroy()
    }

    companion object {
        private const val EXTRA_PLATFORM = "extra_platform"

        fun createIntent(context: Context, platform: Platform): Intent =
            Intent(context, CookieLoginActivity::class.java).apply {
                putExtra(EXTRA_PLATFORM, platform.key)
            }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CookieLoginScreen(
    platform: Platform,
    onWebViewCreated: (WebView) -> Unit,
    onBack: () -> Unit,
    onSaved: (Int) -> Unit,
) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val app = context.applicationContext as MediaSaverApp
    val scope = rememberCoroutineScope()

    var loadProgress by remember { mutableIntStateOf(0) }
    var currentUrl by remember { mutableStateOf(CookieStore.loginStartUrl(platform)) }
    var isSaving by remember { mutableStateOf(false) }
    var webViewHolder by remember { mutableStateOf<WebView?>(null) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            text = "登录 ${platform.displayName}",
                            style = MaterialTheme.typography.titleMedium,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = "完成登录后点击右侧「保存 Cookie」",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "返回")
                    }
                },
                actions = {
                    IconButton(onClick = { webViewHolder?.reload() }) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "刷新")
                    }
                    Button(
                        enabled = !isSaving,
                        onClick = {
                            isSaving = true
                            scope.launch {
                                try {
                                    val cookieManager = CookieManager.getInstance()
                                    cookieManager.flush()
                                    val harvested = CookieStore.cookieHarvestUrls(platform).mapNotNull { (url, domain) ->
                                        val raw = cookieManager.getCookie(url)
                                        if (!raw.isNullOrBlank()) domain to raw else null
                                    }
                                    if (!CookieStore.hasExpectedAuthCookie(platform, harvested)) {
                                        Toast.makeText(
                                            context,
                                            "尚未检测到 ${platform.displayName} 登录态，请先完成账号登录后再点保存",
                                            Toast.LENGTH_LONG,
                                        ).show()
                                        isSaving = false
                                        return@launch
                                    }
                                    val count = app.container.cookieStore.saveFromWebViewCookies(
                                        platform = platform,
                                        domainCookies = harvested,
                                    )
                                    onSaved(count)
                                } catch (err: Throwable) {
                                    Toast.makeText(
                                        context,
                                        err.message ?: "保存 Cookie 失败",
                                        Toast.LENGTH_LONG,
                                    ).show()
                                    isSaving = false
                                }
                            }
                        },
                        modifier = Modifier.padding(end = 8.dp),
                    ) {
                        Icon(Icons.Rounded.Check, contentDescription = null)
                        Text("保存", modifier = Modifier.padding(start = 4.dp))
                    }
                },
            )
        },
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
        ) {
            if (loadProgress in 1..99) {
                LinearProgressIndicator(
                    progress = { loadProgress / 100f },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            Surface(
                color = MaterialTheme.colorScheme.surfaceContainer,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    text = currentUrl,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                )
            }

            AndroidView(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
                factory = { ctx ->
                    createLoginWebView(
                        context = ctx,
                        initialUrl = CookieStore.loginStartUrl(platform),
                        onProgress = { loadProgress = it },
                        onUrlChanged = { currentUrl = it },
                    ).also { wv ->
                        webViewHolder = wv
                        onWebViewCreated(wv)
                    }
                },
            )
        }
    }
}

@SuppressLint("SetJavaScriptEnabled")
private fun createLoginWebView(
    context: Context,
    initialUrl: String,
    onProgress: (Int) -> Unit,
    onUrlChanged: (String) -> Unit,
): WebView {
    val cookieManager = CookieManager.getInstance()
    cookieManager.setAcceptCookie(true)

    return WebView(context).apply {
        cookieManager.setAcceptThirdPartyCookies(this, true)
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            useWideViewPort = true
            loadWithOverviewMode = true
            // Strip "; wv" token so Google Sign-In does not reject embedded WebView with 403 disallowed_useragent
            val defaultUa = userAgentString.orEmpty()
            userAgentString = defaultUa
                .replace("; wv", "")
                .replace(Regex("""Version/\d+\.\d+\s+"""), "")
        }

        webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                onProgress(newProgress)
            }
        }

        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val scheme = request?.url?.scheme?.lowercase().orEmpty()
                // Keep login flow inside WebView; block deep links like intent:// or vnd.youtube://
                return scheme != "http" && scheme != "https"
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                if (!url.isNullOrBlank()) onUrlChanged(url)
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                if (!url.isNullOrBlank()) onUrlChanged(url)
                CookieManager.getInstance().flush()
            }
        }

        loadUrl(initialUrl)
    }
}
