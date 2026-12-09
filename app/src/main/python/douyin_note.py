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
    re.compile(r"share/note/(\d+)"),
    re.compile(r"share/slides/(\d+)"),
    re.compile(r"share/video/(\d+)"),
    re.compile(r"modal_id=(\d+)"),
    re.compile(r"item_ids=(\d+)"),
    re.compile(r"aweme_id=(\d+)"),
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


def _is_note_hint_url(url):
    lower = (url or "").lower()
    return "/note/" in lower or "/slides/" in lower or "share/note/" in lower or "share/slides/" in lower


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


def _has_playable_video(detail):
    video = detail.get("video")
    if not isinstance(video, dict) or not video:
        return False
    for key in ("play_addr", "play_addr_h264", "play_addr_265", "download_addr"):
        addr = video.get(key)
        if isinstance(addr, dict):
            url_list = addr.get("url_list") or []
            if any(isinstance(u, str) and u.startswith("http") for u in url_list):
                return True
            uri = (addr.get("uri") or "").strip()
            if uri:
                return True
    bit_rate = video.get("bit_rate")
    if isinstance(bit_rate, list):
        for br in bit_rate:
            if not isinstance(br, dict):
                continue
            pa = br.get("play_addr")
            if isinstance(pa, dict):
                url_list = pa.get("url_list") or []
                if any(isinstance(u, str) and u.startswith("http") for u in url_list):
                    return True
    return False


def _has_images(detail):
    images = detail.get("images")
    return isinstance(images, list) and len(images) > 0


def _is_non_empty_detail(detail):
    if not isinstance(detail, dict) or not detail:
        return False
    if _has_images(detail):
        return True
    if _has_playable_video(detail):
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


def _prefer_primary_media_candidate(candidates):
    with_images = [c for c in candidates if _has_images(c)]
    if with_images:
        return with_images[0]
    with_video = [c for c in candidates if _has_playable_video(c)]
    if with_video:
        return with_video[0]
    return candidates[0]


def _find_aweme_detail(obj, expected_aweme_id=None):
    candidates = []
    _collect_candidates(obj, candidates)
    if not candidates:
        return None

    expected = str(expected_aweme_id).strip() if expected_aweme_id else ""
    if expected:
        # 1. Exact aweme_id match with primary media (images/video) preferred
        exact_matches = [c for c in candidates if _detail_aweme_id(c) == expected]
        if exact_matches:
            return _prefer_primary_media_candidate(exact_matches)

        # 2. Only fall back to candidates that lack an aweme_id field (never pick a mismatched item!)
        no_id_candidates = [c for c in candidates if not _detail_aweme_id(c)]
        if no_id_candidates:
            return _prefer_primary_media_candidate(no_id_candidates)
        return None

    return _prefer_primary_media_candidate(candidates)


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


def _pick_image_urls(image_obj):
    if not isinstance(image_obj, dict):
        return []
    url_list = image_obj.get("url_list") or image_obj.get("download_url_list") or []
    valid = [u for u in url_list if isinstance(u, str) and u.startswith("http")]
    preferred = [u for u in valid if any(ext in u.lower() for ext in (".jpeg", ".jpg", ".png"))]
    others = [u for u in valid if u not in preferred]
    ordered = []
    for u in preferred + others:
        if u not in ordered:
            ordered.append(u)
    return ordered


def _pick_live_photo_video_urls(image_obj):
    if not isinstance(image_obj, dict):
        return []
    video = image_obj.get("video")
    if not isinstance(video, dict):
        return []
    play_addr = video.get("play_addr")
    if not isinstance(play_addr, dict):
        return []
    return _collect_video_urls(play_addr)


def _pick_live_photo_video_url(image_obj):
    urls = _pick_live_photo_video_urls(image_obj)
    return urls[0] if urls else ""


def _to_no_watermark_url(url):
    if not isinstance(url, str) or not url:
        return ""
    cleaned = url.replace("/playwm/", "/play/")
    cleaned = re.sub(r"([/?])playwm([/?&]|$)", r"\1play\2", cleaned)
    return cleaned


def _collect_video_urls(play_addr, ratio="1080p"):
    if not isinstance(play_addr, dict):
        return []
    raw_urls = [u for u in (play_addr.get("url_list") or []) if isinstance(u, str) and u.startswith("http")]
    no_wm = []
    originals = []
    for u in raw_urls:
        nw = _to_no_watermark_url(u)
        if nw and nw not in no_wm:
            no_wm.append(nw)
        if u not in originals:
            originals.append(u)

    uri = (play_addr.get("uri") or "").strip()
    if uri and not uri.startswith("http") and re.fullmatch(r"[A-Za-z0-9_.-]{8,128}", uri):
        synth = f"https://aweme.snssdk.com/aweme/v1/play/?video_id={uri}&ratio={ratio}&line=0"
        if synth not in no_wm:
            no_wm.append(synth)

    ordered = []
    for u in no_wm + originals:
        if u not in ordered:
            ordered.append(u)
    return ordered


def _pick_video_cover(video_obj):
    if not isinstance(video_obj, dict):
        return ""
    for key in ("origin_cover", "cover", "dynamic_cover", "ai_dynamic_cover"):
        cover_url = _pick_best_image_url(video_obj.get(key))
        if cover_url:
            return cover_url
    return ""


def _format_size_mb(data_size):
    try:
        size_val = int(data_size or 0)
    except (TypeError, ValueError):
        return ""
    if size_val <= 0:
        return ""
    mb = size_val / (1024 * 1024)
    if mb >= 10:
        return f"~{mb:.0f}MB"
    if mb >= 0.1:
        return f"~{mb:.1f}MB"
    return ""


def _resolution_label(width, height):
    try:
        w = int(width or 0)
        h = int(height or 0)
    except (TypeError, ValueError):
        return ""
    if w > 0 and h > 0:
        short_side = min(w, h)
        if short_side >= 2160:
            return "2160p (4K)"
        if short_side >= 1440:
            return "1440p (2K)"
        return f"{short_side}p"
    if h > 0:
        return f"{h}p"
    if w > 0:
        return f"{w}p"
    return ""


def _extract_duration_seconds(detail):
    raw = detail.get("duration")
    if not raw:
        video = detail.get("video") or {}
        if isinstance(video, dict):
            raw = video.get("duration")
    try:
        val = float(raw or 0)
    except (TypeError, ValueError):
        return 0
    if val <= 0:
        return 0
    # Douyin durations are reported in milliseconds (e.g., 15230 -> 15s)
    if val >= 1000:
        return max(1, int(round(val / 1000.0)))
    return int(round(val))


def _extract_video_items(detail):
    video = detail.get("video")
    if not isinstance(video, dict):
        return [], ""

    cover = _pick_video_cover(video)
    items = []
    seen_res = set()
    seen_primary_urls = set()

    # 1. Extract multi-resolution variants from video.bit_rate (highest quality + H.264 preferred)
    bit_rates = video.get("bit_rate")
    if isinstance(bit_rates, list) and bit_rates:
        parsed_variants = []
        for br in bit_rates:
            if not isinstance(br, dict):
                continue
            pa = br.get("play_addr")
            if not isinstance(pa, dict):
                continue
            w = int(pa.get("width") or video.get("width") or 0)
            h = int(pa.get("height") or video.get("height") or 0)
            short_side = min(w, h) if (w > 0 and h > 0) else max(w, h)
            ratio = f"{short_side}p" if short_side > 0 else "1080p"
            urls = _collect_video_urls(pa, ratio=ratio)
            if not urls:
                continue
            is_h264 = 1 if (br.get("is_h264") == 1 or br.get("is_bytevc1") == 0) else 0
            bitrate_val = int(br.get("bit_rate") or 0)
            data_size = int(pa.get("data_size") or 0)
            parsed_variants.append({
                "short_side": short_side,
                "width": w,
                "height": h,
                "is_h264": is_h264,
                "bit_rate": bitrate_val,
                "data_size": data_size,
                "urls": urls,
            })

        parsed_variants.sort(
            key=lambda v: (v["short_side"], v["is_h264"], v["bit_rate"]),
            reverse=True,
        )

        for variant in parsed_variants:
            res_tag = _resolution_label(variant["width"], variant["height"]) or "高清"
            if res_tag in seen_res:
                continue
            primary_url = variant["urls"][0]
            if primary_url in seen_primary_urls:
                continue
            seen_res.add(res_tag)
            seen_primary_urls.add(primary_url)

            size_hint = _format_size_mb(variant["data_size"])
            if not items:
                label = f"无水印原画 {res_tag}"
            else:
                label = f"{res_tag} 无水印"
            if size_hint:
                label = f"{label} ({size_hint})"

            items.append({
                "url": primary_url,
                "type": "VIDEO",
                "thumbnail": cover,
                "quality": label,
                "format_id": f"dy:vid_{len(items)}",
                "ext": "mp4",
                "_candidate_urls": variant["urls"],
            })
            if len(items) >= 4:
                break

    # 2. Fallback / primary extraction from play_addr / play_addr_h264 / download_addr
    if not items:
        fallback_urls = []
        w = int(video.get("width") or 0)
        h = int(video.get("height") or 0)
        data_size = 0
        for key in ("play_addr", "play_addr_h264", "play_addr_265", "download_addr"):
            addr = video.get(key)
            if isinstance(addr, dict):
                if not w:
                    w = int(addr.get("width") or 0)
                if not h:
                    h = int(addr.get("height") or 0)
                if not data_size:
                    data_size = int(addr.get("data_size") or 0)
                for u in _collect_video_urls(addr):
                    if u not in fallback_urls:
                        fallback_urls.append(u)

        if fallback_urls:
            res_tag = _resolution_label(w, h)
            size_hint = _format_size_mb(data_size)
            label = f"无水印视频 ({res_tag})" if res_tag else "无水印视频 (推荐)"
            if size_hint:
                label = f"{label} {size_hint}"
            items.append({
                "url": fallback_urls[0],
                "type": "VIDEO",
                "thumbnail": cover,
                "quality": label,
                "format_id": "dy:vid_0",
                "ext": "mp4",
                "_candidate_urls": fallback_urls,
            })

    return items, cover


def _extract_music_item(detail, cover_thumb=""):
    music = detail.get("music") or {}
    if not isinstance(music, dict):
        return None
    play_url = music.get("play_url") or {}
    if not isinstance(play_url, dict):
        return None
    uri_val = play_url.get("uri") or ""
    music_urls = [u for u in (play_url.get("url_list") or []) if isinstance(u, str) and u.startswith("http")]
    if not music_urls and isinstance(uri_val, str) and uri_val.startswith("http"):
        music_urls = [uri_val]
    if not music_urls:
        return None
    music_title = (music.get("title") or "背景音乐").strip()
    return {
        "url": music_urls[0],
        "type": "AUDIO",
        "thumbnail": cover_thumb,
        "quality": f"背景音: {music_title}",
        "format_id": "dy:bgm_audio",
        "ext": "mp3",
        "_candidate_urls": music_urls,
    }


def _read_bounded_html_with_url(session, target, cancel_token=None, max_bytes=MAX_HTML_BYTES):
    common.check_cancelled(cancel_token)
    if not common.is_safe_remote_url(target):
        raise ValueError("已拦截不安全的抖音链接地址")

    with session.get(target, timeout=20, allow_redirects=True, stream=True) as resp:
        final_url = getattr(resp, "url", None) or target
        if final_url and not common.is_safe_remote_url(final_url):
            raise ValueError("重定向到不安全的目标地址")
        if resp.status_code != 200:
            return "", final_url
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
        return b"".join(chunks).decode(encoding, errors="replace"), final_url


def _read_bounded_html(session, target, cancel_token=None, max_bytes=MAX_HTML_BYTES):
    html, _ = _read_bounded_html_with_url(
        session=session,
        target=target,
        cancel_token=cancel_token,
        max_bytes=max_bytes,
    )
    return html


def _build_candidate_urls(url, aweme_id):
    candidates = []
    if aweme_id:
        if _is_note_hint_url(url):
            candidates.extend([
                f"https://www.iesdouyin.com/share/note/{aweme_id}/",
                f"https://www.iesdouyin.com/share/slides/{aweme_id}/",
                f"https://www.iesdouyin.com/share/video/{aweme_id}/",
                f"https://www.douyin.com/note/{aweme_id}",
            ])
        else:
            candidates.extend([
                f"https://www.iesdouyin.com/share/video/{aweme_id}/",
                f"https://www.iesdouyin.com/share/note/{aweme_id}/",
                f"https://www.douyin.com/video/{aweme_id}",
            ])
    candidates.append(url)

    deduped = []
    for u in candidates:
        if u and u not in deduped:
            deduped.append(u)
    return deduped


def _extract_douyin_data(url, session, cancel_token=None):
    aweme_id = _extract_aweme_id(url)
    candidate_urls = _build_candidate_urls(url, aweme_id)

    detail = None
    last_error = ""
    visited = set()
    idx = 0
    while idx < len(candidate_urls):
        target = candidate_urls[idx]
        idx += 1
        if target in visited:
            continue
        visited.add(target)
        common.check_cancelled(cancel_token)
        try:
            html, final_url = _read_bounded_html_with_url(session, target, cancel_token=cancel_token)
            if not aweme_id and final_url:
                discovered_id = _extract_aweme_id(final_url)
                if discovered_id:
                    aweme_id = discovered_id
                    for extra in _build_candidate_urls(final_url, aweme_id):
                        if extra not in visited and extra not in candidate_urls:
                            candidate_urls.append(extra)
            if html:
                detail = _extract_json_from_html(html, expected_aweme_id=aweme_id)
                if detail:
                    break
        except common.TaskCancelledError:
            raise
        except Exception as exc:
            last_error = common.redact_sensitive_text(str(exc))

    if not detail:
        raise RuntimeError(f"未能从抖音页面提取作品数据 {last_error}".strip())

    author_info = detail.get("author") or {}
    author = (author_info.get("nickname") or author_info.get("unique_id") or "").strip()
    duration = _extract_duration_seconds(detail)

    # Branch 1: Image / Note / Slides / Live-Photo post
    if _has_images(detail):
        title = (detail.get("desc") or "抖音图文作品").strip()
        items = []
        images = detail.get("images") or []
        for img_idx, img in enumerate(images):
            if not isinstance(img, dict):
                continue
            img_urls = _pick_image_urls(img)
            img_url = img_urls[0] if img_urls else ""
            if img_url:
                w = img.get("width")
                h = img.get("height")
                quality = f"{w}x{h}" if w and h else f"高清原图 #{img_idx + 1}"
                items.append({
                    "url": img_url,
                    "type": "IMAGE",
                    "thumbnail": img_url,
                    "quality": quality,
                    "format_id": f"dy:img_{img_idx}",
                    "ext": "jpg",
                    "_candidate_urls": img_urls,
                })

            live_video_urls = _pick_live_photo_video_urls(img)
            if live_video_urls:
                items.append({
                    "url": live_video_urls[0],
                    "type": "VIDEO",
                    "thumbnail": img_url,
                    "quality": f"实况视频 #{img_idx + 1}",
                    "format_id": f"dy:live_{img_idx}",
                    "ext": "mp4",
                    "_candidate_urls": live_video_urls,
                })

        cover_thumb = next((i["thumbnail"] for i in items if i.get("thumbnail")), "")
        music_item = _extract_music_item(detail, cover_thumb=cover_thumb)
        if music_item:
            items.append(music_item)

        if not items:
            raise RuntimeError("该抖音图文链接未包含可下载的媒体资源。")

        types = {i["type"] for i in items}
        if len(types) > 1:
            media_type = "MIXED"
        elif types == {"VIDEO"}:
            media_type = "VIDEO"
        elif types == {"AUDIO"}:
            media_type = "AUDIO"
        else:
            media_type = "GALLERY"

        return title, author, media_type, items, cover_thumb, duration

    # Branch 2: Standard Douyin Video post (no-watermark video + optional BGM extraction)
    if _has_playable_video(detail):
        title = (detail.get("desc") or "抖音视频作品").strip()
        video_items, cover_thumb = _extract_video_items(detail)
        items = list(video_items)
        music_item = _extract_music_item(detail, cover_thumb=cover_thumb)
        if music_item:
            items.append(music_item)
        if not items:
            raise RuntimeError("该抖音视频链接未包含可下载的视频流。")
        return title, author, "VIDEO", items, cover_thumb, duration

    # Branch 3: Audio-only fallback
    music_item = _extract_music_item(detail, cover_thumb="")
    if music_item:
        title = (detail.get("desc") or "抖音音频作品").strip()
        return title, author, "AUDIO", [music_item], "", duration

    raise RuntimeError("该抖音链接未包含可下载的视频、图文或音频资源。")


def _extract_note_data(url, session, cancel_token=None):
    title, author, media_type, items, _cover, _duration = _extract_douyin_data(
        url=url,
        session=session,
        cancel_token=cancel_token,
    )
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


def _strip_internal_fields(items):
    return [
        {
            "url": item["url"],
            "type": item["type"],
            "thumbnail": item.get("thumbnail", ""),
            "quality": item.get("quality", ""),
            "format_id": item.get("format_id", ""),
            "ext": item.get("ext", ""),
        }
        for item in items
    ]


def _select_download_targets(media_type, items, format_id="", selected_indices=None):
    if selected_indices:
        picked = [items[i] for i in selected_indices if 0 <= i < len(items)]
        if picked:
            return picked

    fid = (format_id or "").strip()
    if media_type == "VIDEO":
        if fid in ("dy:bgm_audio", "bestaudio/best"):
            audio_items = [i for i in items if i.get("type") == "AUDIO"]
            if audio_items:
                return [audio_items[0]]
        if fid:
            matched = [i for i in items if i.get("format_id") == fid]
            if matched:
                return [matched[0]]
        video_items = [i for i in items if i.get("type") == "VIDEO"]
        return [video_items[0]] if video_items else [items[0]]

    if fid in ("dy:bgm_audio", "bestaudio/best"):
        audio_items = [i for i in items if i.get("type") == "AUDIO"]
        if audio_items:
            return [audio_items[0]]

    return items


def _download_with_mirrors(
    session,
    item,
    dest_path,
    output_dir,
    ext_resolver,
    progress_cb,
    cancel_token,
):
    candidates = list(item.get("_candidate_urls") or [])
    if item.get("url") and item["url"] not in candidates:
        candidates.insert(0, item["url"])
    if not candidates:
        raise RuntimeError("媒体项缺少可用下载地址")

    last_err = None
    for candidate_url in candidates:
        common.check_cancelled(cancel_token)
        try:
            return common.download_stream_to_file(
                session=session,
                url=candidate_url,
                dest_path=dest_path,
                timeout=60,
                cancel_token=cancel_token,
                progress_cb=progress_cb,
                ext_resolver=ext_resolver,
                output_dir=output_dir,
                reject_html=True,
            )
        except common.TaskCancelledError:
            raise
        except Exception as exc:
            last_err = exc
            continue
    raise last_err if last_err else RuntimeError("所有抖音镜像下载地址均失败")


def parse_note(url, cookie_file="", proxy="", cancel_token=None):
    try:
        common.check_cancelled(cancel_token)
        with _build_douyin_session(cookie_file=cookie_file, proxy=proxy) as session:
            title, author, media_type, items, cover, duration = _extract_douyin_data(
                url=url,
                session=session,
                cancel_token=cancel_token,
            )
        clean_items = _strip_internal_fields(items)
        final_cover = cover or next((i["thumbnail"] for i in clean_items if i.get("thumbnail")), "")
        return {
            "status": "ok",
            "platform": "DOUYIN",
            "title": title,
            "author": author,
            "media_type": media_type,
            "duration": duration,
            "thumbnail": final_cover,
            "items": clean_items,
            "error_message": "",
        }
    except common.TaskCancelledError:
        raise
    except Exception as exc:
        return common.make_error_dict(
            "DOUYIN",
            f"{exc}\n{traceback.format_exc()}",
            media_type="VIDEO",
        )


def download_note(
    url,
    output_dir,
    cookie_file="",
    proxy="",
    format_id="",
    selected_indices=None,
    progress_callback=None,
    cancel_token=None,
):
    os.makedirs(output_dir, exist_ok=True)
    try:
        common.check_cancelled(cancel_token)
        with _build_douyin_session(cookie_file=cookie_file, proxy=proxy) as session:
            title, author, media_type, items, _cover, _duration = _extract_douyin_data(
                url=url,
                session=session,
                cancel_token=cancel_token,
            )

            target_items = _select_download_targets(
                media_type=media_type,
                items=items,
                format_id=format_id,
                selected_indices=selected_indices,
            )

            total = len(target_items)
            prefix = "douyin_video" if media_type == "VIDEO" else "douyin_note"
            for idx, item in enumerate(target_items):
                common.check_cancelled(cancel_token)
                item_type = item.get("type", "IMAGE")
                default_ext = "mp4" if item_type == "VIDEO" else ("mp3" if item_type == "AUDIO" else "jpg")
                ext = common.sanitize_ext(item.get("ext"), default=default_ext)
                dest_path = common.ensure_within_dir(
                    output_dir,
                    os.path.join(output_dir, f"{prefix}_{idx + 1:03d}.{ext}"),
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

                _download_with_mirrors(
                    session=session,
                    item=item,
                    dest_path=dest_path,
                    output_dir=output_dir,
                    ext_resolver=ext_resolver,
                    progress_cb=_on_chunk,
                    cancel_token=cancel_token,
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
            media_type="VIDEO",
        )
