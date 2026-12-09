import io
import os
import threading
import traceback
from urllib.parse import urlparse

import gallery_dl.config as gdl_config
import gallery_dl.job as gdl_job

import common

VIDEO_EXTS = {"mp4", "webm", "mov", "mkv", "m4v", "flv", "ts"}
AUDIO_EXTS = {"mp3", "m4a", "aac", "opus", "ogg", "wav", "flac"}
MAX_GALLERY_ITEMS = 50

_GDL_LOCK = threading.Lock()


def _configure_gdl(cookie_file="", proxy="", output_dir=None):
    gdl_config.clear()
    gdl_config.set(("extractor",), "timeout", 25.0)
    gdl_config.set(("extractor",), "retries", 3)
    gdl_config.set(("extractor",), "image-range", f"1-{MAX_GALLERY_ITEMS}")
    if cookie_file and os.path.isfile(cookie_file):
        gdl_config.set(("extractor",), "cookies", cookie_file)
    if proxy:
        gdl_config.set(("extractor",), "proxy", proxy)
    if output_dir:
        gdl_config.set(("extractor",), "base-directory", output_dir)
        gdl_config.set(("extractor",), "directory", [""])
        gdl_config.set(("extractor",), "filename", "{num:>03}_{filename}.{extension}")
    # Enable videos on twitter & instagram
    gdl_config.set(("extractor", "twitter"), "videos", True)
    gdl_config.set(("extractor", "twitter"), "retweets", False)
    gdl_config.set(("extractor", "instagram"), "videos", True)


def _is_hls_or_ytdl_url(media_url, ext=""):
    raw = (media_url or "").strip().lower()
    if raw.startswith("ytdl:"):
        return True
    ext_lower = (ext or "").strip().lower().lstrip(".")
    if ext_lower in ("m3u8", "mpd"):
        return True
    parsed_path = urlparse(raw).path
    if parsed_path.endswith((".m3u8", ".mpd")) or ".m3u8?" in raw or ".mpd?" in raw:
        return True
    return False


def _guess_item_type(media_url, kwdict):
    raw_ext = (kwdict.get("extension") or "").lower().lstrip(".")
    if not raw_ext:
        clean_url = media_url[5:] if (media_url or "").lower().startswith("ytdl:") else media_url
        path = urlparse(clean_url or "").path
        raw_ext = os.path.splitext(path)[1].lower().lstrip(".")

    if _is_hls_or_ytdl_url(media_url, raw_ext):
        return "VIDEO", "mp4"
    if raw_ext in VIDEO_EXTS:
        return "VIDEO", common.sanitize_ext(raw_ext, default="mp4")
    if raw_ext in AUDIO_EXTS:
        return "AUDIO", common.sanitize_ext(raw_ext, default="m4a")
    return "IMAGE", common.sanitize_ext(raw_ext, default="jpg")


def _extract_entries(url, cookie_file="", proxy="", cancel_token=None):
    common.check_cancelled(cancel_token)
    with _GDL_LOCK:
        try:
            _configure_gdl(cookie_file=cookie_file, proxy=proxy)
            buffer = io.StringIO()
            job = gdl_job.DataJob(url, file=buffer)
            job.run()
            raw_data = list(getattr(job, "data", None) or [])
        finally:
            gdl_config.clear()

    common.check_cancelled(cancel_token)
    meta = {}
    items = []
    errors = []
    for entry in raw_data:
        if not isinstance(entry, tuple) or len(entry) < 2:
            continue
        code = entry[0]
        # Error entry in gallery-dl DataJob uses code == -1
        if code == -1 and isinstance(entry[1], dict):
            err_type = entry[1].get("error") or "Error"
            err_msg = entry[1].get("message") or str(entry[1])
            errors.append(f"{err_type}: {err_msg}")
        # Message.Directory == 2, Message.Url == 3 in gallery_dl
        elif code == 2 and isinstance(entry[1], dict):
            meta.update(entry[1])
        elif code == 3 and len(entry) >= 3:
            if len(items) >= MAX_GALLERY_ITEMS:
                break
            media_url = entry[1]
            if not isinstance(media_url, str) or not media_url.strip():
                continue
            kwdict = entry[2] if isinstance(entry[2], dict) else {}
            if not meta:
                meta.update(kwdict)
            item_type, ext = _guess_item_type(media_url, kwdict)
            is_stream = _is_hls_or_ytdl_url(media_url, kwdict.get("extension") or "")
            width = kwdict.get("width")
            height = kwdict.get("height")
            quality = f"{width}x{height}" if width and height else ext.upper()
            thumb = (
                kwdict.get("thumbnail")
                or kwdict.get("preview")
                or (media_url if item_type == "IMAGE" and not is_stream else "")
            )
            idx = len(items)
            items.append({
                "url": media_url,
                "type": item_type,
                "thumbnail": thumb,
                "quality": quality,
                "format_id": f"gdl:{idx}",
                "ext": ext,
                "_headers": kwdict.get("_http_headers") or {},
                "_is_stream": is_stream,
            })

    if not items and errors:
        raise RuntimeError(common.redact_sensitive_text("; ".join(errors)))

    title = (
        meta.get("description")
        or meta.get("content")
        or meta.get("title")
        or meta.get("post_id")
        or meta.get("tweet_id")
        or "图文帖子"
    )
    if isinstance(title, str):
        title = title.strip().splitlines()[0][:120] if title.strip() else "图文帖子"
    else:
        title = str(title)

    author_obj = meta.get("author") or meta.get("user") or {}
    if isinstance(author_obj, dict):
        author = (
            author_obj.get("nick")
            or author_obj.get("name")
            or author_obj.get("username")
            or author_obj.get("fullname")
            or ""
        )
    else:
        author = str(meta.get("username") or meta.get("fullname") or author_obj or "")

    return title, author.strip(), items


def _referer_for_platform(platform):
    if platform == "INSTAGRAM":
        return "https://www.instagram.com/"
    if platform == "X":
        return "https://x.com/"
    if platform == "BILIBILI":
        return "https://www.bilibili.com/"
    return None


def parse_gallery(url, platform="UNKNOWN", cookie_file="", proxy="", cancel_token=None):
    try:
        title, author, raw_items = _extract_entries(
            url,
            cookie_file=cookie_file,
            proxy=proxy,
            cancel_token=cancel_token,
        )
        if not raw_items:
            return common.make_error_dict(platform, "gallery-dl 未提取到任何媒体项。", media_type="GALLERY")

        # If every extracted item is a ytdl:/HLS stream, defer to yt-dlp for full format selection
        if all(item.get("_is_stream") for item in raw_items):
            return common.make_error_dict(
                platform,
                "检测到流媒体/HLS 视频链接，转交 yt-dlp 解析。",
                media_type="VIDEO",
            )

        clean_items = []
        types = set()
        for item in raw_items:
            types.add(item["type"])
            clean_url = item["url"]
            if clean_url.lower().startswith("ytdl:"):
                clean_url = clean_url[5:]
            clean_items.append({
                "url": clean_url,
                "type": item["type"],
                "thumbnail": item["thumbnail"],
                "quality": item["quality"],
                "format_id": item["format_id"],
                "ext": item["ext"],
            })

        if len(types) > 1:
            media_type = "MIXED"
        elif types == {"VIDEO"}:
            media_type = "VIDEO"
        elif types == {"AUDIO"}:
            media_type = "AUDIO"
        else:
            media_type = "GALLERY"

        cover = next((i["thumbnail"] for i in clean_items if i["thumbnail"]), "")
        return {
            "status": "ok",
            "platform": platform,
            "title": title,
            "author": author,
            "media_type": media_type,
            "thumbnail": cover,
            "items": clean_items,
            "error_message": "",
        }
    except common.TaskCancelledError:
        raise
    except Exception as exc:
        return common.make_error_dict(
            platform,
            f"{exc}\n{traceback.format_exc()}",
            media_type="GALLERY",
        )


def download_gallery(
    url,
    output_dir,
    platform="UNKNOWN",
    cookie_file="",
    proxy="",
    selected_indices=None,
    progress_callback=None,
    cancel_token=None,
    ffmpeg_path="",
):
    os.makedirs(output_dir, exist_ok=True)
    try:
        title, author, raw_items = _extract_entries(
            url,
            cookie_file=cookie_file,
            proxy=proxy,
            cancel_token=cancel_token,
        )
        if not raw_items:
            # Fallback directly to DownloadJob under _GDL_LOCK
            common.check_cancelled(cancel_token)
            with _GDL_LOCK:
                try:
                    _configure_gdl(cookie_file=cookie_file, proxy=proxy, output_dir=output_dir)
                    status_code = gdl_job.DownloadJob(url).run()
                finally:
                    gdl_config.clear()
            if status_code not in (0, None):
                return common.make_error_dict(
                    platform,
                    f"gallery-dl 下载失败 (exit={status_code})",
                    media_type="GALLERY",
                )
            return {
                "status": "ok",
                "platform": platform,
                "title": title or "媒体作品",
                "author": author,
                "media_type": "GALLERY",
                "items": [],
                "error_message": "",
            }

        if selected_indices:
            target_items = [
                raw_items[i] for i in selected_indices if 0 <= i < len(raw_items)
            ]
            if not target_items:
                target_items = raw_items
        else:
            target_items = raw_items

        # If all selected items are ytdl:/HLS streams, return error so router cleanly falls back to yt-dlp
        if all(item.get("_is_stream") for item in target_items):
            return common.make_error_dict(
                platform,
                "检测到流媒体/HLS 链接 (ytdl/m3u8)，交由 yt-dlp 下载处理。",
                media_type="VIDEO",
            )

        total_items = len(target_items)
        downloaded_count = 0
        referer = _referer_for_platform(platform)

        with common.build_session(
            proxy=proxy,
            cookie_file=cookie_file,
            referer=referer,
        ) as session:
            for idx, item in enumerate(target_items):
                common.check_cancelled(cancel_token)
                media_url = item["url"]

                if item.get("_is_stream"):
                    # Delegate embedded ytdl:/HLS stream item inside a mixed gallery to yt-dlp
                    import ytdlp_adapter

                    stream_url = media_url[5:] if media_url.lower().startswith("ytdl:") else media_url
                    if not common.is_safe_remote_url(stream_url):
                        raise ValueError("已拦截不安全的流媒体下载链接")
                    sub_res = ytdlp_adapter.download_media(
                        url=stream_url,
                        output_dir=output_dir,
                        platform=platform,
                        cookie_file=cookie_file,
                        proxy=proxy,
                        ffmpeg_path=ffmpeg_path,
                        cancel_token=cancel_token,
                    )
                    if not sub_res or sub_res.get("status") != "ok":
                        raise RuntimeError(sub_res.get("error_message") if sub_res else "HLS 子项下载失败")
                    downloaded_count += 1
                    common.emit_progress(progress_callback, 10 + int((downloaded_count / total_items) * 85))
                    continue

                default_ext = "mp4" if item["type"] == "VIDEO" else ("m4a" if item["type"] == "AUDIO" else "jpg")
                ext = common.sanitize_ext(item.get("ext"), default=default_ext)
                filename = f"{platform.lower()}_{idx + 1:03d}.{ext}"
                dest_path = common.ensure_within_dir(output_dir, os.path.join(output_dir, filename))
                req_headers = dict(item.get("_headers") or {})

                def _on_chunk(written, expected_len, item_index=idx):
                    if expected_len > 0:
                        item_frac = min(1.0, written / expected_len)
                        overall = 10 + int(((item_index + item_frac) / total_items) * 85)
                        common.emit_progress(progress_callback, overall)

                ext_resolver = common.detect_image_ext if item["type"] == "IMAGE" else None
                common.download_stream_to_file(
                    session=session,
                    url=media_url,
                    dest_path=dest_path,
                    timeout=60,
                    cancel_token=cancel_token,
                    progress_cb=_on_chunk,
                    headers=req_headers,
                    ext_resolver=ext_resolver,
                    output_dir=output_dir,
                    reject_html=True,
                )

                downloaded_count += 1
                overall = 10 + int((downloaded_count / total_items) * 85)
                common.emit_progress(progress_callback, overall)

        types = {i["type"] for i in target_items}
        if len(types) > 1:
            media_type = "MIXED"
        elif types == {"VIDEO"}:
            media_type = "VIDEO"
        elif types == {"AUDIO"}:
            media_type = "AUDIO"
        else:
            media_type = "GALLERY"

        return {
            "status": "ok",
            "platform": platform,
            "title": title,
            "author": author,
            "media_type": media_type,
            "items": [],
            "error_message": "",
        }
    except common.TaskCancelledError:
        raise
    except Exception as exc:
        return common.make_error_dict(
            platform,
            f"{exc}\n{traceback.format_exc()}",
            media_type="GALLERY",
        )
