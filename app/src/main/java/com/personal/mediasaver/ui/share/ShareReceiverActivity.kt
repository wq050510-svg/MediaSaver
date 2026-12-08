package com.personal.mediasaver.ui.share

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.personal.mediasaver.domain.sanitizer.SanitizedLink
import com.personal.mediasaver.domain.sanitizer.UrlSanitizer
import com.personal.mediasaver.ui.common.MediaSaverRoot

class ShareReceiverActivity : ComponentActivity() {

    private var activeLink by mutableStateOf<SanitizedLink?>(null)
    private var requestId by mutableLongStateOf(0L)

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)

        handleShareIntent(intent)
        if (activeLink == null) {
            finishWithoutAnimation()
            return
        }

        setContent {
            MediaSaverRoot(activity = this) { isDark ->
                val link = activeLink
                if (link != null) {
                    ParsePreviewBottomSheet(
                        sanitizedLink = link,
                        requestId = requestId,
                        isDarkTheme = isDark,
                        onDismiss = { finishWithoutAnimation() },
                        onEnqueued = { finishWithoutAnimation() },
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleShareIntent(intent)
        if (activeLink == null) {
            finishWithoutAnimation()
        }
    }

    private fun handleShareIntent(intent: Intent?) {
        if (intent?.action != Intent.ACTION_SEND) {
            activeLink = null
            return
        }
        val sharedText = buildString {
            intent.getStringExtra(Intent.EXTRA_SUBJECT)?.let { append(it).append('\n') }
            intent.getStringExtra(Intent.EXTRA_TEXT)?.let { append(it) }
        }
        val sanitized = UrlSanitizer.extractAndSanitize(sharedText)
        if (sanitized == null) {
            Toast.makeText(this, "未在分享内容中识别到有效链接", Toast.LENGTH_SHORT).show()
            activeLink = null
        } else {
            activeLink = sanitized
            requestId += 1L
        }
    }

    private fun finishWithoutAnimation() {
        finish()
        @Suppress("DEPRECATION")
        overridePendingTransition(0, 0)
    }
}
