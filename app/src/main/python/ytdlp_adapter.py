import os
import traceback

import yt_dlp

import common

MAX_PLAYLIST_ITEMS = 30
_FOREIGN_FORMAT_PREFIXES = ("gdl:", "dy:", "ig:", "ig_", "img_")
_FOREIGN_FORMAT_EXACT = {"0", "bgm_audio"}


def _sanitize_ytdlp_format_id(format_id):
    if not format_id or not isinstance(format_id, str):
        return ""
    fid = format_id.strip()
    if not fid:
        return ""
    if any(ch.isspace() or ord(ch) < 0x20 for ch in fid):
        return ""
    lower = fid.lower()
    if lower in _FOREIGN_FORMAT_EXACT or lower.startswith(_FOREIGN_FORMAT_PREFIXES):
        return ""
    if fid.isdigit() and len(fid) <= 1:
        return ""
    return fid


def _pick_best_thumbnail(thumbnails):
    if not thumbnails:
        return ""
    best = None
    best_score = -1
    for idx, t in enumerate(thumbnails):
        url = t.get("url") or ""
        if not url:
            continue
        w = t.get("width") or 0
        h = t.get("height") or 0
        # Penalize cropped/resized Instagram stp thumbnails like s150x150 / c0.240
        is_original = ("_s" not in url and "_p" not in url and "stp=c" not in url)
        score = (w * h) + (10_000_000 if is_original else 0) + idx
        if score > best_score:
            best_score = score
            best = url
    return best or thumbnails[-1].get("url") or ""


def _pick_best_video_url(formats):
    if not formats:
        return "", "mp4"
    progressive = [
        f for f in formats
        if f.get("url") and (f.get("vcodec") or "none") != "none" and (f.get("acodec") or "none") != "none"
    ]
    pool = progressive if progressive else [f for f in formats if f.get("url")]
    if not pool:
        return "", "mp4"
    pool.sort(key=lambda f: ((f.get("height") or 0), (f.get("tbr") or 0)))
    chosen = pool[-1]
    return chosen.get("url") or "", common.sanitize_ext(chosen.get("ext"), default="mp4")


def _extract_instagram_post_raw(url, cookie_file="", proxy="", cancel_token=None):
    common.check_cancelled(cancel_token)
    opts, _ = _build_common_opts(
        platform="INSTAGRAM",
        cookie_file=cookie_file,
        proxy=proxy,
        ffmpeg_path="",
    )
    with yt_dlp.YoutubeDL(opts) as ydl:
        ie = ydl.get_info_extractor("Instagram")
        raw = ie._real_extract(url)
        if not isinstance(raw, dict):
            return None
        entries = list(raw.get("entries") or []) if raw.get("_type") == "playlist" else [raw]
        items = []
        types = set()
        for idx, entry in enumerate(entries[:MAX_PLAYLIST_ITEMS]):
            common.check_cancelled(cancel_token)
            if not isinstance(entry, dict):
                continue
            formats = entry.get("formats") or []
            thumbs = entry.get("thumbnails") or []
            best_thumb = _pick_best_thumbnail(thumbs) or entry.get("thumbnail") or ""
            if formats:
                vid_url, ext = _pick_best_video_url(formats)
                if vid_url:
                    types.add("VIDEO")
                    items.append({
                        "url": vid_url,
                        "type": "VIDEO",
                        "thumbnail": best_thumb,
                        "quality": f"视频 #{idx + 1}",
                        "format_id": f"ig:{idx}",
                        "ext": ext,
                    })
                    continue
            if best_thumb:
                types.add("IMAGE")
                items.append({
                    "url": best_thumb,
                    "type": "IMAGE",
                    "thumbnail": best_thumb,
                    "quality": f"原图 #{idx + 1}",
                    "format_id": f"ig:{idx}",
                    "ext": "jpg",
                })

        if not items:
            return None

        title = (raw.get("description") or raw.get("title") or "Instagram 作品").strip()
        if title:
            title = title.splitlines()[0][:120]
        author = (raw.get("uploader") or raw.get("channel") or raw.get("uploader_id") or "").strip()
        if len(types) > 1:
            media_type = "MIXED"
        elif types == {"VIDEO"}:
            media_type = "VIDEO"
        else:
            media_type = "GALLERY"

        return {
            "status": "ok",
            "platform": "INSTAGRAM",
            "title": title,
            "author": author,
            "media_type": media_type,
            "thumbnail": items[0]["thumbnail"],
            "items": items,
            "error_message": "",
        }


def _download_direct_items(
    items,
    output_dir,
    platform,
    cookie_file="",
    proxy="",
    selected_indices=None,
    progress_callback=None,
    cancel_token=None,
):
    os.makedirs(output_dir, exist_ok=True)
    if selected_indices:
        target_items = [items[i] for i in selected_indices if 0 <= i < len(items)]
        if not target_items:
            target_items = items
    else:
        target_items = items

    referer = "https://www.instagram.com/" if platform == "INSTAGRAM" else "https://x.com/"
    total = len(target_items)
    with common.build_session(
        proxy=proxy,
        cookie_file=cookie_file,
        referer=referer,
    ) as session:
        for idx, item in enumerate(target_items):
            common.check_cancelled(cancel_token)
            default_ext = "mp4" if item["type"] == "VIDEO" else "jpg"
            ext = common.sanitize_ext(item.get("ext"), default=default_ext)
            dest = common.ensure_within_dir(
                output_dir,
                os.path.join(output_dir, f"{platform.lower()}_{idx + 1:03d}.{ext}"),
            )

            def _on_chunk(written, expected_len, item_index=idx):
                if expected_len > 0:
                    frac = min(1.0, written / expected_len)
                    common.emit_progress(
                        progress_callback,
                        10 + int(((item_index + frac) / total) * 85),
                    )

            ext_resolver = common.detect_image_ext if item["type"] == "IMAGE" else None
            common.download_stream_to_file(
                session=session,
                url=item["url"],
                dest_path=dest,
                timeout=60,
                cancel_token=cancel_token,
                progress_cb=_on_chunk,
                ext_resolver=ext_resolver,
                output_dir=output_dir,
                reject_html=True,
            )
            common.emit_progress(progress_callback, 10 + int(((idx + 1) / total) * 85))


def _try_instagram_raw_download(
    url,
    output_dir,
    cookie_file="",
    proxy="",
    selected_indices=None,
    progress_callback=None,
    cancel_token=None,
):
    ig_parsed = _extract_instagram_post_raw(
        url=url,
        cookie_file=cookie_file,
        proxy=proxy,
        cancel_token=cancel_token,
    )
    if not ig_parsed or not ig_parsed.get("items"):
        return None
    _download_direct_items(
        items=ig_parsed["items"],
        output_dir=output_dir,
        platform="INSTAGRAM",
        cookie_file=cookie_file,
        proxy=proxy,
        selected_indices=selected_indices,
        progress_callback=progress_callback,
        cancel_token=cancel_token,
    )
    return {
        "status": "ok",
        "platform": "INSTAGRAM",
        "title": ig_parsed["title"],
        "author": ig_parsed["author"],
        "media_type": ig_parsed["media_type"],
        "items": [],
        "error_message": "",
    }


def _build_common_opts(
    platform,
    cookie_file="",
    proxy="",
    ffmpeg_path="",
    qjs_path="",
    youtube_fallback_clients=False,
):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "nocolor": True,
        "socket_timeout": 25,
        "retries": 3,
        "fragment_retries": 3,
        "noplaylist": True,
        "playlistend": MAX_PLAYLIST_ITEMS,
        "geo_bypass": True,
    }

    has_cookies = bool(cookie_file and os.path.isfile(cookie_file))
    if platform == "YOUTUBE":
        # Let yt-dlp choose per-client InnerTube headers; sort for Android MP4/H.264/AAC compatibility at best res
        opts["format_sort"] = ["res", "fps", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"]
        if qjs_path and os.path.isfile(qjs_path):
            opts["js_runtimes"] = {"quickjs": {"path": qjs_path}}
        if youtube_fallback_clients:
            fallback_clients = (
                ["tv_downgraded", "tv", "web_safari", "mweb", "web"]
                if has_cookies
                else ["tv_simply", "android_vr", "ios", "android", "tv_downgraded"]
            )
            opts["extractor_args"] = {
                "youtube": {
                    "player_client": fallback_clients,
                }
            }
    else:
        headers = {"User-Agent": common.MOBILE_UA}
        if platform == "BILIBILI":
            headers["Referer"] = "https://www.bilibili.com/"
        elif platform == "DOUYIN":
            headers["Referer"] = "https://www.douyin.com/"
        opts["http_headers"] = headers

    if has_cookies:
        opts["cookiefile"] = cookie_file
    if proxy:
        opts["proxy"] = proxy

    has_ffmpeg = bool(ffmpeg_path and os.path.isfile(ffmpeg_path))
    if has_ffmpeg:
        opts["ffmpeg_location"] = ffmpeg_path
    return opts, has_ffmpeg


def _format_height_label(height, fps=0):
    fps_val = int(round(fps or 0))
    fps_tag = f"{fps_val}" if fps_val >= 50 else ""
    if height >= 2160:
        return f"2160p{fps_tag} (4K)"
    if height >= 1440:
        return f"1440p{fps_tag} (2K)"
    return f"{height}p{fps_tag}"


def _format_size_hint(fmt):
    raw = fmt.get("filesize") or fmt.get("filesize_approx") or 0
    try:
        size_val = int(raw)
    except (TypeError, ValueError):
        return ""
    if size_val <= 0:
        return ""
    mb = size_val / (1024 * 1024)
    if mb >= 100:
        return f"~{mb:.0f}MB"
    if mb >= 1:
        return f"~{mb:.1f}MB"
    return ""


def _extract_quality_items(info, has_ffmpeg, platform):
    thumbnail = info.get("thumbnail") or ""
    items = []
    seen_labels = set()

    formats = info.get("formats") or []
    video_heights = {}
    for fmt in formats:
        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        height = fmt.get("height") or 0
        fmt_id = fmt.get("format_id") or ""
        if vcodec == "none" or not fmt_id:
            continue
        if not has_ffmpeg and acodec == "none":
            continue
        if height > 0:
            prev = video_heights.get(height)
            is_h264 = 1 if vcodec.lower().startswith(("avc", "h264")) else 0
            fps = fmt.get("fps") or 0
            tbr = fmt.get("tbr") or 0
            score = (is_h264, fps, tbr) if platform == "YOUTUBE" else (fps, tbr)
            if prev is None:
                video_heights[height] = (score, fmt)
            elif score > prev[0]:
                video_heights[height] = (score, fmt)

    needs_mux_label = platform in ("BILIBILI", "YOUTUBE")
    if has_ffmpeg:
        best_label = "最佳画质 (自动混流 MP4)" if needs_mux_label else "最佳画质 (推荐)"
        best_format_expr = (
            "bestvideo+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
            if platform == "YOUTUBE"
            else "bestvideo+bestaudio/best"
        )
        items.append({
            "url": info.get("webpage_url") or info.get("url") or "",
            "type": "VIDEO",
            "thumbnail": thumbnail,
            "quality": best_label,
            "format_id": best_format_expr,
            "ext": "mp4",
        })
        seen_labels.add(best_label)
    else:
        best_label = "标准单流 (未检测到 FFmpeg)" if needs_mux_label else "最佳单流画质"
        items.append({
            "url": info.get("webpage_url") or info.get("url") or "",
            "type": "VIDEO",
            "thumbnail": thumbnail,
            "quality": best_label,
            "format_id": "best[ext=mp4]/best",
            "ext": "mp4",
        })
        seen_labels.add(best_label)

    for height in sorted(video_heights.keys(), reverse=True)[:6]:
        _score, fmt = video_heights[height]
        base_label = _format_height_label(height, fmt.get("fps"))
        size_hint = _format_size_hint(fmt)
        label = f"{base_label} ({size_hint})" if size_hint else base_label
        if label in seen_labels:
            continue
        seen_labels.add(label)
        acodec = fmt.get("acodec") or "none"
        fmt_expr = fmt.get("format_id")
        if has_ffmpeg and acodec == "none":
            if platform == "YOUTUBE":
                fmt_expr = f"{fmt_expr}+bestaudio[ext=m4a]/{fmt_expr}+bestaudio/best"
            else:
                fmt_expr = f"{fmt_expr}+bestaudio/best"
        items.append({
            "url": fmt.get("url") or info.get("webpage_url") or "",
            "type": "VIDEO",
            "thumbnail": thumbnail,
            "quality": label,
            "format_id": fmt_expr,
            "ext": common.sanitize_ext(fmt.get("ext"), default="mp4"),
        })

    audio_formats = [
        f for f in formats
        if (f.get("acodec") or "none") != "none" and (f.get("vcodec") or "none") == "none"
    ]
    if audio_formats:
        preferred_audio = next(
            (f for f in reversed(audio_formats) if (f.get("ext") or "").lower() == "m4a"),
            audio_formats[-1],
        )
        audio_ext = common.sanitize_ext(preferred_audio.get("ext"), default="m4a")
        items.append({
            "url": info.get("webpage_url") or "",
            "type": "AUDIO",
            "thumbnail": thumbnail,
            "quality": f"仅提取音频 ({audio_ext.upper()})",
            "format_id": "bestaudio/best",
            "ext": audio_ext,
        })

    return items


def _extract_info_with_youtube_retry(
    url,
    platform,
    opts,
    cookie_file="",
    proxy="",
    ffmpeg_path="",
    qjs_path="",
    download=False,
    cancel_token=None,
):
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=download)
    except Exception:
        if platform != "YOUTUBE" or common.is_cancelled(cancel_token):
            raise
        if opts.get("extractor_args", {}).get("youtube"):
            raise
        retry_opts, _ = _build_common_opts(
            platform=platform,
            cookie_file=cookie_file,
            proxy=proxy,
            ffmpeg_path=ffmpeg_path,
            qjs_path=qjs_path,
            youtube_fallback_clients=True,
        )
        for key in (
            "skip_download",
            "format",
            "merge_output_format",
            "outtmpl",
            "progress_hooks",
            "postprocessor_hooks",
            "restrictfilenames",
            "windowsfilenames",
            "noplaylist",
            "playlist_items",
        ):
            if key in opts:
                retry_opts[key] = opts[key]
        with yt_dlp.YoutubeDL(retry_opts) as ydl:
            return ydl.extract_info(url, download=download)


def parse_media(url, platform="UNKNOWN", cookie_file="", proxy="", ffmpeg_path="", qjs_path="", cancel_token=None):
    opts, has_ffmpeg = _build_common_opts(
        platform=platform,
        cookie_file=cookie_file,
        proxy=proxy,
        ffmpeg_path=ffmpeg_path,
        qjs_path=qjs_path,
    )
    opts["skip_download"] = True

    try:
        common.check_cancelled(cancel_token)
        info = _extract_info_with_youtube_retry(
            url=url,
            platform=platform,
            opts=opts,
            cookie_file=cookie_file,
            proxy=proxy,
            ffmpeg_path=ffmpeg_path,
            qjs_path=qjs_path,
            download=False,
            cancel_token=cancel_token,
        )
        common.check_cancelled(cancel_token)
        if not info:
            return common.make_error_dict(platform, "yt-dlp 未返回有效媒体信息。")

        # Flatten playlist / multi-entry post (e.g., Twitter multi-video tweet)
        if info.get("_type") == "playlist" and info.get("entries"):
            entries = [e for e in info["entries"] if e][:MAX_PLAYLIST_ITEMS]
            if len(entries) == 1:
                info = entries[0]
            elif len(entries) > 1:
                items = []
                for idx, entry in enumerate(entries):
                    items.append({
                        "url": entry.get("url") or entry.get("webpage_url") or "",
                        "type": "VIDEO",
                        "thumbnail": entry.get("thumbnail") or info.get("thumbnail") or "",
                        "quality": f"视频 #{idx + 1}",
                        "format_id": "best",
                        "ext": common.sanitize_ext(entry.get("ext"), default="mp4"),
                    })
                return {
                    "status": "ok",
                    "platform": platform,
                    "title": info.get("title") or info.get("description") or "媒体合集",
                    "author": info.get("uploader") or info.get("channel") or "",
                    "media_type": "MIXED",
                    "duration": 0,
                    "thumbnail": info.get("thumbnail") or (items[0]["thumbnail"] if items else ""),
                    "items": items,
                    "error_message": "",
                }

        title = (info.get("title") or info.get("description") or "未命名视频").strip()
        author = (info.get("uploader") or info.get("creator") or info.get("channel") or "").strip()
        thumbnail = info.get("thumbnail") or _pick_best_thumbnail(info.get("thumbnails") or [])
        raw_duration = info.get("duration") or 0
        try:
            duration = max(0, int(round(float(raw_duration))))
        except (TypeError, ValueError):
            duration = 0
        items = _extract_quality_items(info, has_ffmpeg=has_ffmpeg, platform=platform)

        return {
            "status": "ok",
            "platform": platform,
            "title": title,
            "author": author,
            "media_type": "VIDEO",
            "duration": duration,
            "thumbnail": thumbnail,
            "items": items,
            "error_message": "",
        }
    except common.TaskCancelledError:
        raise
    except Exception as exc:
        if platform == "INSTAGRAM":
            try:
                ig_result = _extract_instagram_post_raw(
                    url=url,
                    cookie_file=cookie_file,
                    proxy=proxy,
                    cancel_token=cancel_token,
                )
                if ig_result and ig_result.get("items"):
                    return ig_result
            except common.TaskCancelledError:
                raise
            except Exception:
                pass
        return common.make_error_dict(platform, f"{exc}\n{traceback.format_exc()}")


def download_media(
    url,
    output_dir,
    platform="UNKNOWN",
    cookie_file="",
    proxy="",
    ffmpeg_path="",
    qjs_path="",
    format_id="",
    selected_indices=None,
    progress_callback=None,
    cancel_token=None,
):
    os.makedirs(output_dir, exist_ok=True)
    opts, has_ffmpeg = _build_common_opts(
        platform=platform,
        cookie_file=cookie_file,
        proxy=proxy,
        ffmpeg_path=ffmpeg_path,
        qjs_path=qjs_path,
    )

    clean_format_id = _sanitize_ytdlp_format_id(format_id)

    if clean_format_id == "bestaudio/best":
        selected_format = "bestaudio[ext=m4a]/bestaudio/best"
    elif has_ffmpeg:
        if clean_format_id:
            selected_format = clean_format_id
        elif platform == "YOUTUBE":
            selected_format = "bestvideo+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
        else:
            selected_format = "bestvideo+bestaudio/best"
        opts["merge_output_format"] = "mp4"
    else:
        # Strictly degrade to single-stream format when libffmpeg.so is absent
        if clean_format_id and "+" not in clean_format_id:
            selected_format = clean_format_id
        else:
            selected_format = "best[ext=mp4]/best"

    if selected_indices:
        valid_1based = sorted({int(i) + 1 for i in selected_indices if int(i) >= 0})
        if valid_1based:
            opts["noplaylist"] = False
            opts["playlist_items"] = ",".join(str(i) for i in valid_1based)

    download_cancelled_cls = getattr(getattr(yt_dlp, "utils", None), "DownloadCancelled", common.TaskCancelledError)

    def _progress_hook(status_dict):
        if common.is_cancelled(cancel_token):
            raise download_cancelled_cls("下载任务已取消")
        st = status_dict.get("status")
        if st == "downloading":
            total = status_dict.get("total_bytes") or status_dict.get("total_bytes_estimate") or 0
            downloaded = status_dict.get("downloaded_bytes") or 0
            if total > 0:
                pct = 5 + int((downloaded / total) * 85)
                common.emit_progress(progress_callback, pct)
        elif st == "finished":
            common.emit_progress(progress_callback, 92)

    def _postprocessor_hook(status_dict):
        if common.is_cancelled(cancel_token):
            raise download_cancelled_cls("下载任务已取消")
        st = status_dict.get("status")
        if st == "started":
            common.emit_progress(progress_callback, 94)
        elif st == "finished":
            common.emit_progress(progress_callback, 97)

    opts.update({
        "format": selected_format,
        "outtmpl": os.path.join(output_dir, "%(id)s_%(autonumber)s.%(ext)s"),
        "progress_hooks": [_progress_hook],
        "postprocessor_hooks": [_postprocessor_hook],
        "restrictfilenames": True,
        "windowsfilenames": True,
    })

    try:
        common.check_cancelled(cancel_token)
        # Always let yt-dlp (+ FFmpeg DASH muxing) run first — do NOT preempt Instagram /p/ video posts!
        info = _extract_info_with_youtube_retry(
            url=url,
            platform=platform,
            opts=opts,
            cookie_file=cookie_file,
            proxy=proxy,
            ffmpeg_path=ffmpeg_path,
            qjs_path=qjs_path,
            download=True,
            cancel_token=cancel_token,
        )
        common.check_cancelled(cancel_token)
        title = ""
        author = ""
        if isinstance(info, dict):
            title = (info.get("title") or info.get("description") or "").strip()
            author = (info.get("uploader") or info.get("creator") or info.get("channel") or "").strip()
        media_type = "AUDIO" if clean_format_id == "bestaudio/best" else "VIDEO"
        return {
            "status": "ok",
            "platform": platform,
            "title": title,
            "author": author,
            "media_type": media_type,
            "items": [],
            "error_message": "",
        }
    except (common.TaskCancelledError, download_cancelled_cls) as exc:
        raise common.TaskCancelledError(str(exc) or "下载任务已取消") from exc
    except Exception as exc:
        if platform == "INSTAGRAM":
            try:
                ig_res = _try_instagram_raw_download(
                    url=url,
                    output_dir=output_dir,
                    cookie_file=cookie_file,
                    proxy=proxy,
                    selected_indices=selected_indices,
                    progress_callback=progress_callback,
                    cancel_token=cancel_token,
                )
                if ig_res:
                    return ig_res
            except common.TaskCancelledError:
                raise
            except Exception:
                pass
        return common.make_error_dict(platform, f"{exc}\n{traceback.format_exc()}")
