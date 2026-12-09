# MediaSaver 系统架构与双引擎设计文档

> 本文档基于 `audit-refactor` 审计加固后的实现编写，详细说明 MediaSaver 的端侧 Kotlin + Chaquopy Python 3.12 双引擎架构、Android 10+ W^X 合规 FFmpeg 混流、结构化后台下载与取消传播、安全防护（SSRF / 凭据脱敏 / 原子落盘 / 路径限制）及跨平台分流策略。

---

## 1. 整体端到端架构

MediaSaver 是纯端侧、零后端服务器的 Android 媒体保存工具：UI 与系统能力由 Kotlin / Jetpack Compose / WorkManager / Room / DataStore / Coil 实现，跨平台解析与下载由 Chaquopy 嵌入的 Python 3.12 双引擎（`yt-dlp`、`gallery-dl`、`douyin_note`）配合共享基础模块 `common.py` 执行。

```mermaid
flowchart TD
    subgraph Entry["入口层 (Compose M3 · Main Thread)"]
        SHARE["系统分享 ACTION_SEND (text/plain)"] --> SRA["ShareReceiverActivity\n(透明浮层 · 单调 requestId)"]
        HOME["HomeScreen\n(窗口焦点剪贴板检测 · 粘贴解析 · 历史筛选)"]
        SET["SettingsScreen\n(分流代理 · 脱敏展示 · 引擎/FFmpeg 诊断)"]
        ROOT["ui/common (MediaSaverRoot · ClipboardUtils)"]
    end

    subgraph Domain["领域与安全清洗层"]
        SAN["UrlSanitizer\n(RFC3986 提取 · 裸 BV · 别名归一 · SSRF 私有 IP 拦截)"]
        ERR["ErrorSanitizer\n(代理 user:pass 脱敏 · Header/Token 擦除)"]
        MOD["MediaModels & Platform\n(URI 代理校验 · MediaType含AUDIO)"]
    end

    subgraph Bridge["桥接、图片代理与后台执行"]
        SHEET["ParsePreviewBottomSheet\n(UNKNOWN 平台二次确认 · 清晰度/多图勾选)"]
        COIL["MediaSaverApp (Coil ImageLoaderFactory)\n(动态分流 ProxySelector + Referer 注入)"]
        BRIDGE["MediaEngineBridge\n(异步预热 + 同步锁 Python.start · PyProgressCallback · PyCancelToken)"]
        WORKER["DownloadWorker (Expedited + dataSync 前台服务)\n(CONFLATED Channel 进度流 · NonCancellable 取消收尾)"]
        EXP["MediaStoreExporter\n(规范路径约束 · 完整 MIME 映射 · API29+ IS_PENDING / API24-28 FileProvider)"]
    end

    subgraph Storage["本地存储 (allowBackup=false)"]
        ROOM[("MediaSaverDatabase\n(Room: download_history · 终态防回写守卫)")]
        DS[("SettingsDataStore\n(分流代理与外观偏好)")]
        CACHE["cacheDir/downloads/{taskId}/\n(启动孤儿目录自动回收)"]
        GALLERY["系统相册\n(Movies / Pictures / Music / MediaSaver)"]
    end

    subgraph Python["端侧 Python 3.12 双引擎 (Chaquopy · arm64-v8a)"]
        ROUTER["router.py\n(统一入口 · 5 跳防 SSRF 短链解析 · 引擎链回退与目录清理 · FFmpeg 探针缓存)"]
        COMMON["common.py\n(SSRF 校验 · 凭据脱敏 · Retry Session · 原子 .part 下载 · 显式 MIME 分类)"]
        GDL["gallery_adapter.py\n(_GDL_LOCK 全局配置互斥 · image-range 1-50 · HLS 交还 yt-dlp)"]
        YTDLP["ytdlp_adapter.py\n(playlistend 30 · YouTube 4K/H.264 排序与回退 · 取消钩子 · FFmpeg DASH 混流)"]
        DY["douyin_note.py\n(5MB 有界流 · raw_decode · 无水印视频提取 · 多镜像回退 · 图文/实况/BGM)"]
        FFMPEG["nativeLibraryDir/libffmpeg.so\n(只读可执行 · Android 10+ W^X 合规)"]
    end

    SRA & HOME --> SAN --> SHEET
    HOME & SHEET --> COIL
    COIL --> DS
    SHEET -->|"parseUrl + PyCancelToken"| BRIDGE
    SHEET -->|"enqueue"| WORKER
    WORKER -->|"downloadMedia + Callback + CancelToken"| BRIDGE
    BRIDGE --> ROUTER
    ROUTER --> COMMON
    ROUTER --> GDL & YTDLP & DY
    GDL & YTDLP & DY --> COMMON
    YTDLP -.->|"ffmpeg_location"| FFMPEG
    ROUTER -->|"落盘临时文件"| CACHE
    WORKER --> EXP --> GALLERY
    WORKER --> ROOM
    HOME --> ROOM
    SET --> DS & BRIDGE
    BRIDGE & WORKER & SHEET & HOME --> ERR
```

---

## 2. 平台路由、回退隔离与原子落盘机制

为彻底消除“部分残片误判成功”“跨引擎 `format_id` 污染”与“全局配置并发竞态”，`router.py` 与各适配器遵循严格隔离协议：

```mermaid
flowchart TD
    IN["router.download(url, platform, format_id, selected_indices, cancel_token)"] --> SAFE["is_safe_remote_url() 拦截环回/私网/保留 IP"]
    SAFE --> SHORT{"是否短链域名?"}
    SHORT -->|"是"| RESOLVE["手动 allow_redirects=False (≤5 跳)\n每跳校验 SSRF · 拒绝 /login /passport /captcha 重定向"]
    SHORT -->|"否"| DETECT["确定 resolved_platform (含 bili2233.cn)"]
    RESOLVE --> DETECT

    DETECT --> CHAIN{"按平台与意图构建引擎链"}
    CHAIN -->|"bestaudio/best (非抖音)"| C_AUD["[ytdlp]"]
    CHAIN -->|"X / IG / B站动态"| C_GDL["[gallery_adapter → ytdlp_adapter]"]
    CHAIN -->|"抖音视频 / 图文 / 实况"| C_DYN["[douyin_note → ytdlp_adapter]"]
    CHAIN -->|"YouTube / B站视频 / 其他"| C_YT["[ytdlp_adapter]"]

    C_AUD & C_GDL & C_DYN & C_YT --> RUN["执行当前引擎\n• gallery_dl 持 _GDL_LOCK 互斥\n• 非本引擎 format_id (gdl:/dy:/ig:) 自动隔离\n• 流式写入 *.part → HTML 拦截 → 校验长度 → os.replace"]

    RUN --> CHECK{"result.status == 'ok' 且\n_scan_output_files 非空?"}
    CHECK -->|"是"| DONE["跳过软链与非媒体文件 (.vtt/.part/.json)\n输出标准 JSON (支持 AUDIO/VIDEO/GALLERY/MIXED)"]
    CHECK -->|"否且存在下一回退引擎"| CLEAN["_clear_output_dir() 彻底清空残片后切换引擎"] --> RUN
    CHECK -->|"全部失败"| FAIL["_clear_output_dir() + redact_sensitive_text() 返回 error"]
```

---

## 3. `DownloadWorker` 结构化进度与取消时序

```mermaid
sequenceDiagram
    autonumber
    participant UI as ParsePreviewSheet / HomeScreen
    participant WM as WorkManager (Expedited)
    participant W as DownloadWorker
    participant CH as Channel<Int> (CONFLATED)
    participant BR as MediaEngineBridge + Python
    participant DB as Room (DownloadHistoryDao)
    participant EX as MediaStoreExporter

    UI->>DB: 插入 QUEUED 记录
    UI->>WM: enqueue OneTimeWorkRequest (CONNECTED + Expedited)
    WM->>W: doWork()
    W->>W: 启动子协程 progressJob 串行消费 Channel
    W->>BR: downloadMedia(onProgress, cancelToken)
    loop 下载进度回传
        BR-->>CH: trySend(clamped 0..99)
        CH-->>W: 节流更新 Room (仅当 status IN QUEUED/DOWNLOADING) + 通知
    end

    alt 用户删除任务 / 系统取消 Worker
        WM--xW: CancellationException
        W->>BR: cancelToken.cancel() (中止 iter_content / yt-dlp hook)
        W->>DB: withContext(NonCancellable) markFailed("任务已取消")
        W->>W: finally 清理 cacheDir/downloads/{taskId}/ 并重抛 CancellationException
    else 下载成功返回
        W->>CH: close() 并 progressJob.cancelAndJoin() (杜绝晚到进度覆写终态!)
        W->>DB: updateMetadata (非空保护 author) + updateProgress(EXPORTING, 95)
        W->>EX: exportFiles(files, expectedRootDir = tempDir)
        EX-->>W: List<ExportedMedia> (content:// URI)
        W->>DB: markSuccess(savedCount, primaryContentUri, mimeType)
        W->>W: finally 清理 tempDir
    end
```

---

## 4. 安全与合规设计矩阵（`audit-refactor`）

| 维度 | 加固措施 | 源码位置 |
| :--- | :--- | :--- |
| **Android 10+ W^X 合规** | `libffmpeg.so` 置于 `jniLibs/arm64-v8a` + `useLegacyPackaging = true`，仅从只读 `nativeLibraryDir` 执行，并校验 `canExecute()` 与缓存 `-version` 探针 | `app/build.gradle.kts`, `MediaEngineBridge.kt`, `router.py` |
| **SSRF 纵深防护** | Kotlin `UrlSanitizer.isSafeExternalUrl()` 与 Python `common.is_safe_remote_url()` 双端拦截环回/私网/链路本地/数字 IP；Share 弹窗对 `UNKNOWN` 平台要求二次确认 | `UrlSanitizer.kt`, `common.py`, `ParsePreviewSheet.kt` |
| **凭据与备份安全** | `ErrorSanitizer.redact()` 与 `common.redact_sensitive_text()` 脱敏代理 `user:pass@` 与敏感头；`allowBackup="false"` + `data_extraction_rules.xml`；`network_security_config.xml` 仅放行本机环回明文代理 | `ErrorSanitizer.kt`, `common.py`, `AndroidManifest.xml` |
| **文件与存储安全** | 规范路径约束 (`isWithinDirectory` / `ensure_within_dir`)、跳过符号链接、剥离文件名控制字符/前导点/BiDi 反转符；API 24–28 通过 `FileProvider` 返回 `content://` URI | `MediaStoreExporter.kt`, `res/xml/file_paths.xml`, `common.py` |
| **内存与并发防护** | `gallery_dl` 全局配置 `_GDL_LOCK` 互斥、`image-range 1-50`、`playlistend 30`、`douyin_note` 5 MB 流上限；启动异步回收孤儿缓存与僵死任务；`Python.start()` 离主线程异步预热 | `gallery_adapter.py`, `ytdlp_adapter.py`, `douyin_note.py`, `MediaSaverApp.kt` |
| **R8 / ProGuard 兼容** | 显式保留 `PyProgressCallback`、`PyCancelToken`、`@Keep` 与 `@Serializable` 模型，避免开启混淆后跨语言反射失效 | `app/proguard-rules.pro` |

---

## 5. 测试与 CI 验证体系

- **Python 单元测试**（`app/src/test/python/`，共 28 项，`python -m unittest discover -s app/src/test/python -v`）：覆盖 SSRF 拦截、凭据脱敏、MIME/音频 `.webm` 分类、原子 `.part` 与 HTML 误返回拦截、回退目录清空、`format_id` 隔离、`bili2233.cn`/YouTube 识别、YouTube 4K/H.264 格式选择与客户端回退、抖音无水印视频/多镜像回退/BGM、`douyin_note` `raw_decode` 与 Live Photo。
- **Kotlin 单元测试**（`app/src/test/java/`，共 25 项，`./gradlew testDebugUnitTest`）：覆盖 `UrlSanitizer`（粘连中文/保留编码/私有 IP/别名/YouTube 清洗）、`ProxySettings`（IPv6/端口范围/YouTube 海外分流）、`ErrorSanitizer`、`MediaSaverApp` 海外图片域名、`ParsedMedia` 时长格式化与 `MediaStoreExporter` 文件名与路径约束。
- **GitHub Actions CI**（`.github/workflows/ci.yml`）：最小权限 `contents: read`，串联执行 Python `py_compile` + `unittest` + Gradle `testDebugUnitTest lintDebug assembleDebug`。
