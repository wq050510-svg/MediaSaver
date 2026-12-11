package com.personal.mediasaver.ui.settings

import android.os.Build
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.BrightnessAuto
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Cookie
import androidx.compose.material.icons.rounded.DarkMode
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.FileOpen
import androidx.compose.material.icons.rounded.LightMode
import androidx.compose.material.icons.rounded.Login
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.VpnKey
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.personal.mediasaver.MediaSaverApp
import com.personal.mediasaver.data.local.CookieStore
import com.personal.mediasaver.domain.model.AppearanceSettings
import com.personal.mediasaver.domain.model.EngineHealth
import com.personal.mediasaver.domain.model.Platform
import com.personal.mediasaver.domain.model.ProxySettings
import com.personal.mediasaver.domain.model.ThemeMode
import com.personal.mediasaver.domain.sanitizer.ErrorSanitizer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as MediaSaverApp
    val scope = rememberCoroutineScope()

    val appearance by app.container.settingsDataStore.appearanceSettingsFlow
        .collectAsState(initial = AppearanceSettings())
    // Use initial = null to prevent first-frame race overwriting loaded saved proxy URL
    val proxySettingsState by app.container.settingsDataStore.proxySettingsFlow
        .collectAsState(initial = null)
    val proxySettings = proxySettingsState ?: ProxySettings()

    var proxyInput by remember { mutableStateOf("") }
    var proxyInputInitialized by remember { mutableStateOf(false) }
    var engineHealth by remember { mutableStateOf<EngineHealth?>(null) }
    var checkingHealth by remember { mutableStateOf(true) }
    var healthRefreshTick by remember { mutableIntStateOf(0) }
    val cookieStatuses by app.container.cookieStore.statusFlow.collectAsState(initial = emptyMap())
    var pendingImportPlatform by remember { mutableStateOf(Platform.YOUTUBE) }

    val loginLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult(),
    ) {
        app.container.cookieStore.refreshStatuses()
    }

    val importCookieLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) {
            val targetPlatform = pendingImportPlatform
            scope.launch {
                try {
                    val rawText = withContext(Dispatchers.IO) {
                        context.contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use {
                            it.readText()
                        }.orEmpty()
                    }
                    val count = app.container.cookieStore.saveImportedNetscapeText(
                        platform = targetPlatform,
                        rawText = rawText,
                    )
                    Toast.makeText(
                        context,
                        "已导入 $count 条 ${targetPlatform.displayName} Cookie",
                        Toast.LENGTH_SHORT,
                    ).show()
                } catch (err: Throwable) {
                    Toast.makeText(
                        context,
                        err.message ?: "导入 Cookie 失败",
                        Toast.LENGTH_LONG,
                    ).show()
                }
            }
        }
    }

    LaunchedEffect(proxySettingsState) {
        val loaded = proxySettingsState
        if (loaded != null && !proxyInputInitialized) {
            proxyInput = loaded.proxyUrl
            proxyInputInitialized = true
        }
    }

    LaunchedEffect(healthRefreshTick) {
        checkingHealth = true
        engineHealth = app.container.engineBridge.checkHealth()
        checkingHealth = false
    }

    val trimmedInput = proxyInput.trim()
    val isProxyValid = trimmedInput.isEmpty() || ProxySettings.isValidProxyUrl(trimmedInput)
    val canSaveProxy = isProxyValid && (trimmedInput.isNotEmpty() || proxySettings.proxyUrl.isNotEmpty())

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                ),
                title = { Text("设置与诊断", style = MaterialTheme.typography.titleLarge) },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "返回")
                    }
                },
            )
        }
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // 1. Appearance & Night Mode Card
            SettingsCard {
                SectionTitle(icon = Icons.Rounded.DarkMode, title = "外观与夜晚模式")

                val modes = ThemeMode.entries
                SingleChoiceSegmentedButtonRow(
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    modes.forEachIndexed { index, mode ->
                        SegmentedButton(
                            shape = SegmentedButtonDefaults.itemShape(index = index, count = modes.size),
                            selected = appearance.themeMode == mode,
                            onClick = {
                                scope.launch {
                                    app.container.settingsDataStore.updateAppearance(themeMode = mode)
                                }
                            },
                            icon = {
                                Icon(
                                    imageVector = when (mode) {
                                        ThemeMode.SYSTEM -> Icons.Rounded.BrightnessAuto
                                        ThemeMode.LIGHT -> Icons.Rounded.LightMode
                                        ThemeMode.DARK -> Icons.Rounded.DarkMode
                                    },
                                    contentDescription = null,
                                    modifier = Modifier.size(16.dp),
                                )
                            },
                            label = {
                                Text(
                                    text = mode.label,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            },
                        )
                    }
                }

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                            Text("跟随系统动态取色", style = MaterialTheme.typography.bodyLarge)
                            Text(
                                "关闭以使用定制靛蓝护眼配色，开启则提取壁纸主题色",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        Switch(
                            checked = appearance.dynamicColor,
                            onCheckedChange = { enabled ->
                                scope.launch {
                                    app.container.settingsDataStore.updateAppearance(dynamicColor = enabled)
                                }
                            },
                        )
                    }
                }
            }

            // 2. Proxy & Split-Tunnel Card
            SettingsCard {
                SectionTitle(icon = Icons.Rounded.VpnKey, title = "代理与分流设置")

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text("启用网络代理", style = MaterialTheme.typography.bodyLarge)
                        Text(
                            "透传至 requests / yt-dlp / gallery-dl 端侧引擎与封面加载",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Switch(
                        checked = proxySettings.enabled,
                        onCheckedChange = { enabled ->
                            scope.launch {
                                app.container.settingsDataStore.updateProxySettings(enabled = enabled)
                            }
                        },
                    )
                }

                OutlinedTextField(
                    value = proxyInput,
                    onValueChange = { proxyInput = it },
                    label = { Text("代理地址") },
                    placeholder = { Text("http://127.0.0.1:7890") },
                    singleLine = true,
                    isError = !isProxyValid,
                    shape = RoundedCornerShape(14.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        unfocusedContainerColor = MaterialTheme.colorScheme.surfaceContainer,
                        focusedContainerColor = MaterialTheme.colorScheme.surfaceContainer,
                    ),
                    supportingText = {
                        if (!isProxyValid) {
                            Text("格式无效，请输入 http(s):// 或 socks5(h):// 开头加合法端口 (1-65535)")
                        } else if (proxySettings.proxyUrl.isNotBlank()) {
                            Text("当前已保存：${ErrorSanitizer.maskProxyUrl(proxySettings.proxyUrl)}（留空保存可清除）")
                        } else {
                            Text("支持 http(s):// 与 socks5(h)://，例如 socks5://127.0.0.1:10808")
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                ) {
                    Button(
                        enabled = canSaveProxy,
                        shape = RoundedCornerShape(12.dp),
                        onClick = {
                            scope.launch {
                                app.container.settingsDataStore.updateProxySettings(proxyUrl = trimmedInput)
                                val toastText = if (trimmedInput.isEmpty()) "代理地址已清除" else "代理地址已保存"
                                Toast.makeText(context, toastText, Toast.LENGTH_SHORT).show()
                            }
                        },
                    ) {
                        Text(if (trimmedInput.isEmpty() && proxySettings.proxyUrl.isNotEmpty()) "清除代理地址" else "保存代理地址")
                    }
                }

                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text("仅对海外平台启用代理", style = MaterialTheme.typography.bodyLarge)
                        Text(
                            "开启后抖音与 B 站保持直连，仅 YouTube / X / Instagram 走代理",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Switch(
                        checked = proxySettings.onlyOverseas,
                        onCheckedChange = { onlyOverseas ->
                            scope.launch {
                                app.container.settingsDataStore.updateProxySettings(onlyOverseas = onlyOverseas)
                            }
                        },
                    )
                }
            }

            // 3. Account Cookies Card (YouTube bot-check / Bilibili / X / IG)
            SettingsCard {
                SectionTitle(icon = Icons.Rounded.Cookie, title = "账号 Cookie（YouTube / 平台登录）")
                Text(
                    text = "用于解决 YouTube 代理 IP 人机验证（Sign in to confirm you're not a bot）及登录受限内容。Cookie 仅保存在本机应用私有目录，不会上传。",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                CookieStore.SUPPORTED_COOKIE_PLATFORMS.forEachIndexed { idx, platform ->
                    if (idx > 0) {
                        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    }
                    val status = cookieStatuses[platform]
                    val configured = status?.isConfigured == true
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = platform.displayName,
                                style = MaterialTheme.typography.titleSmall,
                            )
                            Surface(
                                color = if (configured) {
                                    MaterialTheme.colorScheme.tertiaryContainer
                                } else {
                                    MaterialTheme.colorScheme.surfaceContainerHigh
                                },
                                shape = RoundedCornerShape(8.dp),
                            ) {
                                Text(
                                    text = if (configured) "已配置 (${status!!.cookieCount} 条)" else "未配置",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (configured) {
                                        MaterialTheme.colorScheme.onTertiaryContainer
                                    } else {
                                        MaterialTheme.colorScheme.onSurfaceVariant
                                    },
                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                                )
                            }
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            FilledTonalButton(
                                onClick = {
                                    loginLauncher.launch(CookieLoginActivity.createIntent(context, platform))
                                },
                                shape = RoundedCornerShape(10.dp),
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(Icons.Rounded.Login, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(modifier = Modifier.width(5.dp))
                                Text("网页登录", maxLines = 1)
                            }
                            OutlinedButton(
                                onClick = {
                                    pendingImportPlatform = platform
                                    importCookieLauncher.launch(arrayOf("text/plain", "*/*"))
                                },
                                shape = RoundedCornerShape(10.dp),
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(Icons.Rounded.FileOpen, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(modifier = Modifier.width(5.dp))
                                Text("导入 .txt", maxLines = 1)
                            }
                            if (configured) {
                                IconButton(
                                    onClick = {
                                        scope.launch {
                                            app.container.cookieStore.clearCookies(platform)
                                            Toast.makeText(
                                                context,
                                                "已清除 ${platform.displayName} Cookie",
                                                Toast.LENGTH_SHORT,
                                            ).show()
                                        }
                                    },
                                ) {
                                    Icon(
                                        imageVector = Icons.Rounded.DeleteOutline,
                                        contentDescription = "清除 Cookie",
                                        tint = MaterialTheme.colorScheme.error,
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // 4. Engine Diagnostics & FFmpeg Card
            SettingsCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    SectionTitle(icon = Icons.Rounded.Memory, title = "端侧引擎与 FFmpeg 检测")
                    IconButton(onClick = { healthRefreshTick++ }) {
                        Icon(
                            imageVector = Icons.Rounded.Refresh,
                            contentDescription = "重新检测",
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }

                if (checkingHealth) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        modifier = Modifier.padding(vertical = 8.dp),
                    ) {
                        CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                        Text("正在检测 Python 双引擎与 FFmpeg…", style = MaterialTheme.typography.bodyMedium)
                    }
                } else {
                    val health = engineHealth
                    if (health != null) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            EngineMetricTile("Python", health.pythonVersion, Modifier.weight(1f))
                            EngineMetricTile("yt-dlp", health.ytDlpVersion, Modifier.weight(1f))
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            EngineMetricTile("gallery-dl", health.galleryDlVersion, Modifier.weight(1f))
                            EngineMetricTile("requests", health.requestsVersion, Modifier.weight(1f))
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            EngineMetricTile(
                                "QuickJS (YouTube JS)",
                                if (health.quickjsAvailable) "已就绪" else "未检测到",
                                Modifier.weight(1f),
                            )
                        }

                        val bannerContainer = if (health.ffmpegAvailable) {
                            MaterialTheme.colorScheme.tertiaryContainer
                        } else {
                            MaterialTheme.colorScheme.errorContainer
                        }
                        val bannerContent = if (health.ffmpegAvailable) {
                            MaterialTheme.colorScheme.onTertiaryContainer
                        } else {
                            MaterialTheme.colorScheme.onErrorContainer
                        }
                        val bannerIconTint = if (health.ffmpegAvailable) {
                            MaterialTheme.colorScheme.tertiary
                        } else {
                            MaterialTheme.colorScheme.error
                        }

                        Surface(
                            color = bannerContainer,
                            shape = RoundedCornerShape(14.dp),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Row(
                                modifier = Modifier.padding(12.dp),
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                                verticalAlignment = Alignment.Top,
                            ) {
                                Icon(
                                    imageVector = if (health.ffmpegAvailable) {
                                        Icons.Rounded.CheckCircle
                                    } else {
                                        Icons.Rounded.WarningAmber
                                    },
                                    contentDescription = null,
                                    tint = bannerIconTint,
                                    modifier = Modifier.size(20.dp),
                                )
                                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text(
                                        text = if (health.ffmpegAvailable) {
                                            "FFmpeg 已就绪 · B 站 / YouTube 高清混流可用"
                                        } else {
                                            "未检测到 FFmpeg"
                                        },
                                        style = MaterialTheme.typography.titleSmall,
                                        color = bannerContent,
                                    )
                                    Text(
                                        text = if (health.ffmpegAvailable) {
                                            health.ffmpegPath
                                        } else {
                                            "B 站与 YouTube 下载将自动降级为单流格式。放入 arm64-v8a 版 libffmpeg.so 后重新打包即可启用 1080P/4K 混流。"
                                        },
                                        style = MaterialTheme.typography.bodySmall,
                                        color = bannerContent.copy(alpha = 0.85f),
                                        fontFamily = if (health.ffmpegAvailable) FontFamily.Monospace else FontFamily.Default,
                                        maxLines = 3,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
                        }
                    }
                }
            }

            Spacer(modifier = Modifier.height(16.dp))
        }
    }
}

@Composable
private fun SettingsCard(content: @Composable () -> Unit) {
    Card(
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            content()
        }
    }
}

@Composable
private fun SectionTitle(icon: ImageVector, title: String) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Box(
            modifier = Modifier
                .size(32.dp)
                .clip(RoundedCornerShape(10.dp))
                .background(MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.8f)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.primary,
                modifier = Modifier.size(18.dp),
            )
        }
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
        )
    }
}

@Composable
private fun EngineMetricTile(label: String, value: String, modifier: Modifier = Modifier) {
    Surface(
        color = MaterialTheme.colorScheme.surfaceContainer,
        shape = RoundedCornerShape(12.dp),
        modifier = modifier,
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                text = value,
                style = MaterialTheme.typography.bodyMedium,
                fontFamily = FontFamily.Monospace,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}
