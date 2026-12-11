<div align="center">

# MediaSaver

**纯端侧 · 零后端服务器的 Android 跨平台媒体保存工具**

Chaquopy 内置 Python 3.12 双引擎 · Android 10+ W^X 合规 FFmpeg 混流 · 透明系统分享弹窗

[![Android CI](https://github.com/wq050510-svg/MediaSaver/actions/workflows/ci.yml/badge.svg)](https://github.com/wq050510-svg/MediaSaver/actions/workflows/ci.yml)
[![Platform](https://img.shields.io/badge/Android-7.0%2B%20(API%2024%2B%20·%20arm64--v8a)-3DDC84?style=flat-square&logo=android&logoColor=white)](https://developer.android.com)
[![Kotlin](https://img.shields.io/badge/Kotlin-2.0-7F52FF?style=flat-square&logo=kotlin&logoColor=white)](https://kotlinlang.org)
[![Python](https://img.shields.io/badge/Python-3.12%20(Chaquopy)-3776AB?style=flat-square&logo=python&logoColor=white)](https://chaquo.com/chaquopy/)
[![License: MIT](https://img.shields.io/badge/License-MIT-black?style=flat-square)](LICENSE)

[核心特性](#-核心特性) · [支持平台](#-支持平台与能力矩阵) · [系统架构](ARCHITECTURE.md) · [本地构建](#-本地构建与测试) · [反馈问题](https://github.com/wq050510-svg/MediaSaver/issues)

</div>

---

## 📱 支持平台与能力矩阵

| 平台 | 视频 | 音频 | 单图 / 多图轮播 | 解析特性说明 |
| :--- | :---: | :---: | :---: | :--- |
| **抖音（Douyin）** | ✅（无水印） | ✅ | ✅（图文 `/note/` / 实况） | 支持脏分享文案清洗、防 SSRF 短链追踪、免 Cookie 无水印多清晰度视频提取（含多镜像回退）、图文高清原图、Live Photo 与背景音提取 |
| **哔哩哔哩（Bilibili）** | ✅ | ✅ | ✅（动态 `/opus/`） | 支持完整链接、短链（`b23.tv` / `bili2233.cn`）与裸 `BV` 号识别；内置 `libffmpeg.so` 时自动混流 DASH 高清音视频为 MP4，支持动态图文解析 |
| **YouTube** | ✅（最高 4K） | ✅（M4A） | — | 支持 `youtube.com`、`youtu.be`、`m.youtube.com`、`music.youtube.com` 及 Shorts；内置 QuickJS (`libqjs.so`) + `yt-dlp-ejs` 完整解锁客户端，支持应用内网页登录 / 导入 `cookies.txt` 解决代理 IP 登录验证，智能优先 H.264/AAC 混流 |
| **X（Twitter）** | ✅ | — | ✅ | 支持视频、多图推文解析；可走独立海外分流代理 |
| **Instagram** | ✅ | — | ✅（Carousel / 混合帖） | 支持 Reels、单图与多图轮播解析；可走独立海外分流代理 |

---

## ✨ 核心特性

- **纯端侧 Python 3.12 双引擎（零后端）**：通过 **Chaquopy** 在设备本地嵌入 `yt-dlp`、`gallery-dl`、`requests` 与 `PySocks`，无需部署服务器，仅编译 `arm64-v8a` 单架构以控制包体。
- **全平台脏链接清洗与纵深安全防护**：`UrlSanitizer` 按 RFC 3986 精确提取链接并剥离粘连中文/追踪参数，Kotlin 与 Python 双端拦截环回/私网 SSRF，错误日志与通知自动脱敏代理凭据，下载使用原子 `.part` 落盘与规范路径约束。
- **Android 10+ W^X 合规 FFmpeg 混流**：通过 `jniLibs` + `useLegacyPackaging = true` 从只读可执行的 `nativeLibraryDir/libffmpeg.so` 加载静态 FFmpeg（启动期校验可执行与 `-version` 探针，绝不在 `filesDir` / `cacheDir` 执行二进制），异常或未放置时自动降级单流不崩溃。
- **透明系统分享弹窗与分流图片加载**：注册 `ACTION_SEND (text/plain)`，在当前 App 上方以 Material 3 `ModalBottomSheet` 浮层弹出解析预览，内置 Coil 分流代理 `ImageLoader` 确保海外封面正常预览，未识别来源支持二次确认防误抓取。
- **后台下载、取消传播与系统相册落盘**：基于 `WorkManager`（Expedited + `dataSync` 前台服务）通过 `Channel` 串行上报进度并向 Python 引擎实时传播取消令牌；完成后通过 `MediaStore`（API 29+）或 `FileProvider`（API 24–28）安全写入 `Movies/Pictures/Music/MediaSaver` 并自动清理缓存与启动孤儿文件。
- **分流代理与昼夜主题**：支持 `http://` 与 `socks5://` 代理，内置 **「仅对海外平台启用代理 (YouTube / X / Instagram)」** 分流开关；支持跟随系统 / 浅色 / 夜晚模式一键切换。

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
│   │   │   ├── model/         # Platform、ParsedMedia、MediaItem、EngineHealth、URI 代理校验
│   │   │   └── sanitizer/     # UrlSanitizer（RFC3986 清洗/SSRF 防护）、ErrorSanitizer（凭据脱敏）
│   │   ├── ui/
│   │   │   ├── common/        # MediaSaverRoot 主题封装、隐私感知 ClipboardUtils
│   │   │   ├── main/          # 主界面、窗口焦点剪贴板识别与可筛选下载历史
│   │   │   ├── share/         # 透明 ShareReceiverActivity 与解析预览 BottomSheet
│   │   │   ├── settings/      # 分流代理、主题切换、引擎版本与 FFmpeg 状态诊断
│   │   │   └── theme/         # Material 3 昼夜主题
│   │   └── worker/            # DownloadWorker（Expedited + Channel 进度 + PyCancelToken 取消）
│   ├── python/
│   │   ├── common.py          # 共享工具：SSRF 校验、凭据脱敏、Retry Session、原子 .part、MIME 分类
│   │   ├── router.py          # 统一 Kotlin 入口：health_check() / parse() / download() + 回退清理
│   │   ├── ytdlp_adapter.py   # yt-dlp 封装（解析、取消钩子、YouTube 4K/H.264 排序与客户端回退、FFmpeg DASH 混流）
│   │   ├── gallery_adapter.py # gallery-dl 封装（_GDL_LOCK 互斥、image-range 上限、HLS 交还）
│   │   └── douyin_note.py     # 抖音视频与图文统一解析器（免 Cookie 无水印视频、多清晰度、5MB 有界流、Live Photo、BGM）
│   └── jniLibs/arm64-v8a/     # 可选放置静态 libffmpeg.so（见下方构建步骤）
├── ARCHITECTURE.md            # 系统架构图、路由状态机与安全设计矩阵
└── app/src/test/              # 53 项离线单元测试（25 Kotlin JUnit + 28 Python unittest）
```

---

## 🛠️ 本地构建与测试

### 1. 环境要求

- **JDK 17**
- **Android SDK**（API 35，`minSdk = 24`，`targetSdk = 35`）
- **Python 3.12**（供 Chaquopy 在构建期打包 Python 依赖）

> 构建脚本会自动探测系统环境与常见 Windows Python 3.12 路径；如需手动指定构建用 Python，可传入 `-Pchaquopy.buildPython=/path/to/python3.12` 或设置环境变量 `CHAQUOPY_BUILD_PYTHON`。

### 2. 下载 Android NDK 原生 `arm64-v8a` FFmpeg（可选，用于 B 站 / YouTube DASH 高清混流）

仓库通过 `.gitignore` 忽略预编译 `.so` 二进制。必须使用 **Android NDK（Bionic）编译的 PIE 可执行文件**（通用桌面 Linux glibc 静态版会被 Android 应用沙箱 `seccomp-bpf` 拦截）。克隆后执行：

```bash
curl -fL -o /tmp/ffmpeg-android-arm64.zip \
  https://github.com/husen-hn/ffmpeg-android-binary/releases/download/v2.0.0/arm64-v8a.zip
unzip -o /tmp/ffmpeg-android-arm64.zip -d /tmp/ffmpeg-android
cp /tmp/ffmpeg-android/arm64-v8a/bin/ffmpeg  app/src/main/jniLibs/arm64-v8a/libffmpeg.so
cp /tmp/ffmpeg-android/arm64-v8a/bin/ffprobe app/src/main/jniLibs/arm64-v8a/libffprobe.so
cp /tmp/ffmpeg-android/arm64-v8a/lib/*.so    app/src/main/jniLibs/arm64-v8a/
```

### 3. 运行单元测试与编译 Debug APK

```bash
# 运行 Python 引擎语法检查与 28 项离线单元测试
python3 -m py_compile app/src/main/python/*.py
python3 -m unittest discover -s app/src/test/python -v

# 运行 Kotlin 单元测试、Android Lint 并构建 Debug APK
./gradlew testDebugUnitTest lintDebug assembleDebug

# 如需显式指定 Python 3.12 路径（例如 macOS / Linux）
./gradlew testDebugUnitTest lintDebug assembleDebug -Pchaquopy.buildPython="$(which python3.12)"
```

构建产物输出路径：`app/build/outputs/apk/debug/app-debug.apk`

---

## ⚠️ 免责声明

- 本项目仅供**个人学习与离线备份公开媒体内容**使用，所有解析与下载操作均完全在用户本机执行，不内置、不提供、不存储任何第三方受版权保护的媒体内容。
- 使用者应严格遵守目标平台的服务条款及所在地区的版权法律法规，切勿用于任何商业用途或侵权传播。

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。
