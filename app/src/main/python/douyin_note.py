import json
import os
import re
import traceback
from urllib.parse import unquote

import common

IOS_SAFARI_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

MAX_HTML_BYTES = 5 * 1024 * 1024

AWEME_ID_PATTERNS = [
    re.compile(r"/note/(\d+)"),
    re.compile(r"/slides/(\d+)"),
    re.compile(r"/video/(\d+)"),
    re.compile(r"modal_id=(\d+)"),
    re.compile(r"item_ids=(\d+)"),
]

_ROUTER_DATA_ASSIGN_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*")
_RENDER_DATA_RE = re.compile(
    r'<script[^>]+id=["\']RENDER_DATA["\'][^>]*>(.*?)</script>',
    flags=re.DOTALL | re.IGNORECASE,
)


def _extract_aweme_id(url):
    for pattern in AWEME_ID_PATTERNS:
        m = pattern.search(url or "")
        if m:
            return m.group(1)
    return None


def _build_douyin_session(cookie_file="", proxy=""):
    session = common.build_session(
        proxy=proxy,
        cookie_file=cookie_file,
        referer="https://www.douyin.com/",
        user_agent=IOS_SAFARI_UA,
    )
    session.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    return session


def _is_non_empty_detail(detail):
    if not isinstance(detail, dict) or not detail:
        return False
    images = detail.get("images")
    if isinstance(images, list) and len(images) > 0:
        return True
    music = detail.get("music")
    if isinstance(music, dict):
        play_url = music.get("play_url") or {}
        if isinstance(play_url, dict):
            if play_url.get("url_list") or (play_url.get("uri") or "").startswith("http"):
                return True
    return False


def _detail_aweme_id(detail):
    raw = detail.get("aweme_id") or detail.get("awemeId") or ""
    return str(raw).strip() if raw is not None else ""


def _collect_candidates(obj, candidates):
    if isinstance(obj, dict):
        if "aweme_detail" in obj and isinstance(obj["aweme_detail"], dict):
            if _is_non_empty_detail(obj["aweme_detail"]):
                candidates.append(obj["aweme_detail"])
        if "item_list" in obj and isinstance(obj["item_list"], list):
            for entry in obj["item_list"]:
                if _is_non_empty_detail(entry):
                    candidates.append(entry)
        if _is_non_empty_detail(obj):
            candidates.append(obj)
        for val in obj.values():
            if isinstance(val, (dict, list)):
                _collect_candidates(val, candidates)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                _collect_candidates(item, candidates)


def _find_aweme_detail(obj, expected_aweme_id=None):
    candidates = []
    _collect_candidates(obj, candidates)
    if not candidates:
        return None

    expected = str(expected_aweme_id).strip() if expected_aweme_id else ""
    if expected:
        # 1. Exact aweme_id match with images preferred
        exact_matches = [c for c in candidates if _detail_aweme_id(c) == expected]
        if exact_matches:
            with_images = [c for c in exact_matches if isinstance(c.get("images"), list) and c.get("images")]
            return with_images[0] if with_images else exact_matches[0]

        # 2. Only fall back to candidates that lack an aweme_id field (never pick a mismatched item!)
        no_id_candidates = [c for c in candidates if not _detail_aweme_id(c)]
        if no_id_candidates:
            with_images = [c for c in no_id_candidates if isinstance(c.get("images"), list) and c.get("images")]
            return with_images[0] if with_images else no_id_candidates[0]
        return None

    with_images = [c for c in candidates if isinstance(c.get("images"), list) and c.get("images")]
    return with_images[0] if with_images else candidates[0]


def _extract_json_from_html(html, expected_aweme_id=None):
    if not html:
        return None

    decoder = json.JSONDecoder()
    # Pattern 1: window._ROUTER_DATA = {...} parsed with raw_decode
    for match in _ROUTER_DATA_ASSIGN_RE.finditer(html):
        idx = match.end()
        while idx < len(html) and html[idx].isspace():
            idx += 1
        if idx >= len(html) or html[idx] != "{":
            continue
        try:
            data, _ = decoder.raw_decode(html, idx)
            detail = _find_aweme_detail(data, expected_aweme_id=expected_aweme_id)
            if detail:
                return detail
        except Exception:
            continue

    # Pattern 2: <script id="RENDER_DATA" type="application/json">URL_ENCODED</script>
    render_match = _RENDER_DATA_RE.search(html)
    if render_match:
        try:
            decoded = unquote(render_match.group(1).strip())
            data = json.loads(decoded)
            detail = _find_aweme_detail(data, expected_aweme_id=expected_aweme_id)
            if detail:
                return detail
        except Exception:
            pass

    return None


def _pick_best_image_url(image_obj):
    if not isinstance(image_obj, dict):
        return ""
    url_list = image_obj.get("url_list") or image_obj.get("download_url_list") or []
    valid = [u for u in url_list if isinstance(u, str) and u.startswith("http")]
    if not valid:
        return ""
    # Prefer jpeg/png over webp/heic when available for maximum gallery compatibility
    for u in valid:
        lower = u.lower()
        if ".jpeg" in lower or ".jpg" in lower or ".png" in lower:
            return u
    return valid[0]


def _pick_live_photo_video_url(image_obj):
    if not isinstance(image_obj, dict):
        return ""
    video = image_obj.get("video")
    if not isinstance(video, dict):
        return ""
    play_addr = video.get("play_addr")
    if not isinstance(play_addr, dict):
        return ""
    url_list = play_addr.get("url_list") or []
    for u in url_list:
        if isinstance(u, str) and u.startswith("http"):
            return u
    return ""


def _read_bounded_html(session, target, cancel_token=None, max_bytes=MAX_HTML_BYTES):
    common.check_cancelled(cancel_token)
    if not common.is_safe_remote_url(target):
        raise ValueError("已拦截不安全的抖音链接地址")

    with session.get(target, timeout=20, allow_redirects=True, stream=True) as resp:
        final_url = getattr(resp, "url", None) or target
        if final_url and not common.is_safe_remote_url(final_url):
            raise ValueError("重定向到不安全的目标地址")
        if resp.status_code != 200:
            return ""
        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            common.check_cancelled(cancel_token)
            if not chunk:
                continue
            remaining = max_bytes - total
            if remaining <= 0:
                break
            if len(chunk) > remaining:
                chunks.append(chunk[:remaining])
                total += remaining
                break
            chunks.append(chunk)
            total += len(chunk)
        encoding = resp.encoding or "utf-8"
        return b"".join(chunks).decode(encoding, errors="replace")


def _extract_note_data(url, session, cancel_token=None):
    aweme_id = _extract_aweme_id(url)

    candidate_urls = []
    if aweme_id:
        candidate_urls.append(f"https://www.iesdouyin.com/share/note/{aweme_id}/")
        candidate_urls.append(f"https://www.douyin.com/note/{aweme_id}")
    candidate_urls.append(url)

    detail = None
    last_error = ""
    for target in candidate_urls:
        common.check_cancelled(cancel_token)
        try:
            html = _read_bounded_html(session, target, cancel_token=cancel_token)
            if html:
                detail = _extract_json_from_html(html, expected_aweme_id=aweme_id)
                if detail:
                    break
        except common.TaskCancelledError:
            raise
        except Exception as exc:
            last_error = common.redact_sensitive_text(str(exc))

    if not detail:
        raise RuntimeError(f"未能从抖音图文页面提取作品数据 {last_error}".strip())

    title = (detail.get("desc") or "抖音图文作品").strip()
    author_info = detail.get("author") or {}
    author = (author_info.get("nickname") or author_info.get("unique_id") or "").strip()

    items = []
    images = detail.get("images") or []
    for idx, img in enumerate(images):
        if not isinstance(img, dict):
            continue
        img_url = _pick_best_image_url(img)
        if img_url:
            w = img.get("width")
            h = img.get("height")
            quality = f"{w}x{h}" if w and h else f"高清原图 #{idx + 1}"
            items.append({
                "url": img_url,
                "type": "IMAGE",
                "thumbnail": img_url,
                "quality": quality,
                "format_id": f"dy:img_{idx}",
                "ext": "jpg",
            })

        live_video_url = _pick_live_photo_video_url(img)
        if live_video_url:
            items.append({
                "url": live_video_url,
                "type": "VIDEO",
                "thumbnail": img_url,
                "quality": f"实况视频 #{idx + 1}",
                "format_id": f"dy:live_{idx}",
                "ext": "mp4",
            })

    # Extract background music if present (safe against uri=None)
    music = detail.get("music") or {}
    play_url = music.get("play_url") or {}
    uri_val = play_url.get("uri") or ""
    music_urls = [u for u in (play_url.get("url_list") or []) if isinstance(u, str) and u.startswith("http")]
    if not music_urls and isinstance(uri_val, str) and uri_val.startswith("http"):
        music_urls = [uri_val]
    if music_urls:
        music_title = (music.get("title") or "背景音乐").strip()
        cover_thumb = next((i["thumbnail"] for i in items if i.get("thumbnail")), "")
        items.append({
            "url": music_urls[0],
            "type": "AUDIO",
            "thumbnail": cover_thumb,
            "quality": f"背景音: {music_title}",
            "format_id": "dy:bgm_audio",
            "ext": "mp3",
        })

    if not items:
        raise RuntimeError("该抖音链接未包含可下载的图文或音频资源。")

    types = {i["type"] for i in items}
    if len(types) > 1:
        media_type = "MIXED"
    elif types == {"VIDEO"}:
        media_type = "VIDEO"
    elif types == {"AUDIO"}:
        media_type = "AUDIO"
    else:
        media_type = "GALLERY"

    return title, author, media_type, items


def _resolve_audio_ext(content_type, final_url, first_bytes):
    ct = (content_type or "").lower()
    if "mp4" in ct or "m4a" in ct:
        return "m4a"
    if "aac" in ct:
        return "aac"
    if "ogg" in ct:
        return "ogg"
    if "wav" in ct:
        return "wav"
    return "mp3"


def parse_note(url, cookie_file="", proxy="", cancel_token=None):
    try:
        common.check_cancelled(cancel_token)
        with _build_douyin_session(cookie_file=cookie_file, proxy=proxy) as session:
            title, author, media_type, items = _extract_note_data(
                url=url,
                session=session,
                cancel_token=cancel_token,
            )
        cover = next((i["thumbnail"] for i in items if i.get("thumbnail")), "")
        return {
            "status": "ok",
            "platform": "DOUYIN",
            "title": title,
            "author": author,
            "media_type": media_type,
            "thumbnail": cover,
            "items": items,
            "error_message": "",
        }
    except common.TaskCancelledError:
        raise
    except Exception as exc:
        return common.make_error_dict(
            "DOUYIN",
            f"{exc}\n{traceback.format_exc()}",
            media_type="GALLERY",
        )


def download_note(
    url,
    output_dir,
    cookie_file="",
    proxy="",
    selected_indices=None,
    progress_callback=None,
    cancel_token=None,
):
    os.makedirs(output_dir, exist_ok=True)
    try:
        common.check_cancelled(cancel_token)
        with _build_douyin_session(cookie_file=cookie_file, proxy=proxy) as session:
            title, author, media_type, items = _extract_note_data(
                url=url,
                session=session,
                cancel_token=cancel_token,
            )

            if selected_indices:
                target_items = [items[i] for i in selected_indices if 0 <= i < len(items)]
                if not target_items:
                    target_items = items
            else:
                target_items = items

            total = len(target_items)
            for idx, item in enumerate(target_items):
                common.check_cancelled(cancel_token)
                item_type = item.get("type", "IMAGE")
                default_ext = "mp4" if item_type == "VIDEO" else ("mp3" if item_type == "AUDIO" else "jpg")
                ext = common.sanitize_ext(item.get("ext"), default=default_ext)
                dest_path = common.ensure_within_dir(
                    output_dir,
                    os.path.join(output_dir, f"douyin_note_{idx + 1:03d}.{ext}"),
                )

                if item_type == "IMAGE":
                    ext_resolver = common.detect_image_ext
                elif item_type == "AUDIO":
                    ext_resolver = _resolve_audio_ext
                else:
                    ext_resolver = None

                def _on_chunk(written, expected_len, item_index=idx):
                    if expected_len > 0:
                        frac = min(1.0, written / expected_len)
                        common.emit_progress(
                            progress_callback,
                            10 + int(((item_index + frac) / total) * 85),
                        )

                common.download_stream_to_file(
                    session=session,
                    url=item["url"],
                    dest_path=dest_path,
                    timeout=60,
                    cancel_token=cancel_token,
                    progress_cb=_on_chunk,
                    ext_resolver=ext_resolver,
                    output_dir=output_dir,
                )
                common.emit_progress(progress_callback, 10 + int(((idx + 1) / total) * 85))

        target_types = {i["type"] for i in target_items}
        if len(target_types) > 1:
            final_media_type = "MIXED"
        elif target_types == {"VIDEO"}:
            final_media_type = "VIDEO"
        elif target_types == {"AUDIO"}:
            final_media_type = "AUDIO"
        else:
            final_media_type = "GALLERY"

        return {
            "status": "ok",
            "platform": "DOUYIN",
            "title": title,
            "author": author,
            "media_type": final_media_type,
            "items": [],
            "error_message": "",
        }
    except common.TaskCancelledError:
        raise
    except Exception as exc:
        return common.make_error_dict(
            "DOUYIN",
            f"{exc}\n{traceback.format_exc()}",
            media_type="GALLERY",
        )
