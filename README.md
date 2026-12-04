<div align="center">

# MediaSaver

**纯端侧 · 零后端服务器的 Android 跨平台媒体保存工具**

Chaquopy 内置 Python 3.12 双引擎 · Android 10+ W^X 合规 FFmpeg 混流 · 透明系统分享弹窗

[![Android CI](https://github.com/wq050510-svg/MediaSaver/actions/workflows/ci.yml/badge.svg)](https://github.com/wq050510-svg/MediaSaver/actions/workflows/ci.yml)
[![Platform](https://img.shields.io/badge/Android-7.0%2B%20(API%2024%2B%20·%20arm64--v8a)-3DDC84?style=flat-square&logo=android&logoColor=white)](https://developer.android.com)
[![Kotlin](https://img.shields.io/badge/Kotlin-2.0-7F52FF?style=flat-square&logo=kotlin&logoColor=white)](https://kotlinlang.org)
[![Python](https://img.shields.io/badge/Python-3.12%20(Chaquopy)-3776AB?style=flat-square&logo=python&logoColor=white)](https://chaquo.com/chaquopy/)
[![License: MIT](https://img.shields.io/badge/License-MIT-black?style=flat-square)](LICENSE)

[核心特性](#-核心特性) · [支持平台](#-支持平台与能力矩阵) · [本地构建](#-本地构建与测试) · [反馈问题](https://github.com/wq050510-svg/MediaSaver/issues)

</div>

---

## 📱 支持平台与能力矩阵

| 平台 | 视频 | 音频 | 单图 / 多图轮播 | 解析特性说明 |
| :--- | :---: | :---: | :---: | :--- |
| **抖音（Douyin）** | ✅ | ✅ | ✅（图文 `/note/`） | 支持脏分享文案清洗、短链 302 追踪、图文高清原图与背景音提取 |
| **哔哩哔哩（Bilibili）** | ✅ | ✅ | — | 支持完整链接与裸 `BV` 号识别；内置 `libffmpeg.so` 时自动混流 DASH 高清音视频为 MP4，未放置时平滑降级单流 |
| **X（Twitter）** | ✅ | — | ✅ | 支持视频、多图推文解析；可走独立海外分流代理 |
| **Instagram** | ✅ | — | ✅（Carousel / 混合帖） | 支持 Reels、单图与多图轮播解析；可走独立海外分流代理 |

---

## ✨ 核心特性

- **纯端侧 Python 3.12 双引擎（零后端）**：通过 **Chaquopy** 在设备本地嵌入 `yt-dlp`、`gallery-dl`、`requests` 与 `PySocks`，无需部署服务器，仅编译 `arm64-v8a` 单架构以控制包体。
- **全平台脏链接清洗与路由**：`UrlSanitizer` 自动从 App 分享文案中提取有效链接或 B 站裸 BV 号，剥离追踪参数并自动追踪短链 302 重定向。
- **Android 10+ W^X 合规 FFmpeg 混流**：通过 `jniLibs` + `useLegacyPackaging = true` 从只读可执行的 `nativeLibraryDir/libffmpeg.so` 加载静态 FFmpeg（绝不在 `filesDir` / `cacheDir` 执行二进制），未放置时自动降级单流不崩溃。
- **透明系统分享弹窗**：注册 `ACTION_SEND (text/plain)`，在当前 App 上方以 Material 3 `ModalBottomSheet` 浮层弹出解析预览，支持视频清晰度切换与 3 列多图网格勾选，关闭即退出不留白屏。
- **后台下载与系统相册落盘**：基于 `WorkManager` 前台通知实时汇报进度，下载完成后通过 `MediaStore` 自动归类写入 `Movies/MediaSaver`、`Pictures/MediaSaver`、`Music/MediaSaver` 并清理临时缓存。
- **分流代理与昼夜主题**：支持 `http://` 与 `socks5://` 代理，内置 **「仅对 X / Instagram 启用代理」** 分流开关；支持跟随系统 / 浅色 / 夜晚模式一键切换。

---

## 🏗️ 架构与目录结构

```text
MediaSaver/
├── app/src/main/
│   ├── java/com/personal/mediasaver/
│   │   ├── data/
│   │   │   ├── engine/        # Chaquopy Kotlin-Python 桥接 (MediaEngineBridge)、MediaStoreExporter
│   │   │   └── local/         # Room 下载历史库 (DAO/Entity)、DataStore 代理与偏好配置
│   │   ├── domain/
│   │   │   ├── model/         # Platform、ParsedMedia、MediaItem、EngineHealth
│   │   │   └── sanitizer/     # UrlSanitizer（链接清洗、BV 号识别、追踪参数剥离）
│   │   ├── ui/
│   │   │   ├── main/          # 主界面、剪贴板自动识别与可筛选下载历史
│   │   │   ├── share/         # 透明 ShareReceiverActivity 与解析预览 BottomSheet
│   │   │   ├── settings/      # 分流代理、主题切换、引擎版本与 FFmpeg 状态诊断
│   │   │   └── theme/         # Material 3 昼夜主题
│   │   └── worker/            # DownloadWorker（WorkManager 前台通知下载与相册导出）
│   ├── python/
│   │   ├── router.py          # 统一 Kotlin 入口：health_check() / parse() / download()
│   │   ├── ytdlp_adapter.py   # yt-dlp 封装（解析、进度回调、FFmpeg DASH 混流）
│   │   ├── gallery_adapter.py # gallery-dl 封装（多图轮播与混合媒体）
│   │   └── douyin_note.py     # 抖音图文 /note/ 轻量解析器
│   └── jniLibs/arm64-v8a/     # 可选放置静态 libffmpeg.so（见下方构建步骤）
└── app/src/test/              # URL 清洗、代理路由与领域模型单元测试
```

---

## 🛠️ 本地构建与测试

### 1. 环境要求

- **JDK 17**
- **Android SDK**（API 35，`minSdk = 24`，`targetSdk = 35`）
- **Python 3.12**（供 Chaquopy 在构建期打包 Python 依赖）

> 构建脚本会自动探测系统环境与常见 Windows Python 3.12 路径；如需手动指定构建用 Python，可传入 `-Pchaquopy.buildPython=/path/to/python3.12` 或设置环境变量 `CHAQUOPY_BUILD_PYTHON`。

### 2. 下载静态 `arm64-v8a` FFmpeg（可选，用于 B 站 DASH 高清混流）

仓库通过 `.gitignore` 忽略 50MB 级预编译二进制。如需开启 B 站音视频混流，克隆后执行：

```bash
curl -fL -o app/src/main/jniLibs/arm64-v8a/libffmpeg.so \
  https://github.com/eugeneware/ffmpeg-static/releases/latest/download/ffmpeg-linux-arm64
```

### 3. 运行单元测试与编译 Debug APK

```bash
# 运行单元测试并构建 APK
./gradlew testDebugUnitTest assembleDebug

# 如需显式指定 Python 3.12 路径（例如 macOS / Linux）
./gradlew testDebugUnitTest assembleDebug -Pchaquopy.buildPython="$(which python3.12)"
```

构建产物输出路径：`app/build/outputs/apk/debug/app-debug.apk`

---

## ⚠️ 免责声明

- 本项目仅供**个人学习与离线备份公开媒体内容**使用，所有解析与下载操作均完全在用户本机执行，不内置、不提供、不存储任何第三方受版权保护的媒体内容。
- 使用者应严格遵守目标平台的服务条款及所在地区的版权法律法规，切勿用于任何商业用途或侵权传播。

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。
