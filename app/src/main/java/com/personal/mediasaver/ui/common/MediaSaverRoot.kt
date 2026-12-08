package com.personal.mediasaver.ui.common

import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import com.personal.mediasaver.MediaSaverApp
import com.personal.mediasaver.domain.model.AppearanceSettings
import com.personal.mediasaver.ui.theme.MediaSaverTheme
import com.personal.mediasaver.ui.theme.resolveDarkTheme

@Composable
fun MediaSaverRoot(
    activity: ComponentActivity,
    content: @Composable (isDarkTheme: Boolean) -> Unit,
) {
    val app = activity.application as MediaSaverApp
    val appearance by app.container.settingsDataStore.appearanceSettingsFlow
        .collectAsState(initial = AppearanceSettings())
    val isDark = resolveDarkTheme(appearance.themeMode)

    LaunchedEffect(isDark) {
        activity.enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT) { isDark },
            navigationBarStyle = SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT) { isDark },
        )
    }

    MediaSaverTheme(
        darkTheme = isDark,
        dynamicColor = appearance.dynamicColor,
    ) {
        content(isDark)
    }
}
