package com.personal.mediasaver.ui.common

import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.os.Build

object ClipboardUtils {

    private const val LEGACY_EXTRA_IS_SENSITIVE = "android.content.extra.IS_SENSITIVE"

    fun copyText(context: Context, label: String, text: String) {
        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
        clipboard.setPrimaryClip(ClipData.newPlainText(label, text))
    }

    fun readText(context: Context): String? {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return null
        val description = cm.primaryClipDescription
        if (description != null && isSensitiveClip(description)) {
            return null
        }
        val clip = cm.primaryClip ?: return null
        if (clip.itemCount == 0) return null
        if (isSensitiveClip(clip.description)) return null
        return clip.getItemAt(0).coerceToText(context)?.toString()
    }

    private fun isSensitiveClip(description: ClipDescription?): Boolean {
        val extras = description?.extras ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (extras.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE, false)) {
                return true
            }
        }
        return extras.getBoolean(LEGACY_EXTRA_IS_SENSITIVE, false)
    }
}
