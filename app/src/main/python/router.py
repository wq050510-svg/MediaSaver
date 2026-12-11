import json
import os
import shutil
import subprocess
import sys
import threading
import traceback
from urllib.parse import urljoin, urlparse

import requests

import common
import douyin_note
import gallery_adapter
import ytdlp_adapter

SHORT_LINK_HOSTS = {
    "v.douyin.com",
    "b23.tv",
    "bili2233.cn",
    "t.co",
    "instagr.am",
}

_REJECTED_REDIRECT_PREFIXES = (
    "/passport/",
    "/login",
    "/verify",
    "/captcha",
    "/accounts/login",
    "/i/flow/login",
    "/challenge/",
)

_MAX_SHORT_REDIRECT_HOPS = 5

_FFMPEG_CACHE_LOCK = threading.Lock()
_FFMPEG_VERIFY_CACHE = {}
_QJS_VERIFY_CACHE = {}


def _detect_platform(url):
    try:
        host = (urlparse(url).hostname or "").strip().rstrip(".").lower()
    except Exception:
        host = ""
    if (
        host == "douyin.com"
        or host.endswith(".douyin.com")
        or host == "iesdouyin.com"
        or host.endswith(".iesdouyin.com")
    ):
        return "DOUYIN"
    if (
        host == "bilibili.com"
        or host.endswith(".bilibili.com")
        or host == "b23.tv"
        or host.endswith(".b23.tv")
        or host == "bili2233.cn"
        or host.endswith(".bili2233.cn")
    ):
        return "BILIBILI"
    if (
        host in ("youtube.com", "youtu.be", "youtube-nocookie.com")
        or host.endswith(".youtube.com")
        or host.endswith(".youtu.be")
        or host.endswith(".youtube-nocookie.com")
    ):
        return "YOUTUBE"
    if (
        host in ("x.com", "twitter.com", "t.co", "vxtwitter.com", "fxtwitter.com", "fixupx.com")
        or host.endswith(".x.com")
        or host.endswith(".twitter.com")
        or host.endswith(".vxtwitter.com")
        or host.endswith(".fxtwitter.com")
        or host.endswith(".fixupx.com")
    ):
        return "X"
    if (
        host in ("instagram.com", "instagr.am", "ddinstagram.com")
        or host.endswith(".instagram.com")
        or host.endswith(".ddinstagram.com")
    ):
        return "INSTAGRAM"
    return "UNKNOWN"


def _is_rejected_redirect_target(target_url):
    try:
        parsed = urlparse(target_url)
    except Exception:
        return True
    path_lower = (parsed.path or "").lower()
    for prefix in _REJECTED_REDIRECT_PREFIXES:
        if path_lower == prefix.rstrip("/") or path_lower.startswith(prefix):
            return True
    # Reject bounce to bare homepage without identifying query params
    if path_lower in ("", "/") and not parsed.query:
        return True
    return False


def _resolve_short_url(url, cookie_file="", proxy="", cancel_token=None):
    if not common.is_safe_remote_url(url):
        raise ValueError("已拦截不安全的链接地址（内网地址或无效协议）")

    try:
        host = (urlparse(url).hostname or "").strip().rstrip(".").lower()
    except Exception:
        return url

    if host not in SHORT_LINK_HOSTS and not any(host.endswith("." + h) for h in SHORT_LINK_HOSTS):
        return url

    current_url = url
    try:
        with common.build_session(proxy=proxy, cookie_file=cookie_file) as session:
            for _ in range(_MAX_SHORT_REDIRECT_HOPS):
                common.check_cancelled(cancel_token)
                if not common.is_safe_remote_url(current_url):
                    raise ValueError("短链重定向到不安全的目标地址")

                with session.get(current_url, allow_redirects=False, timeout=15, stream=True) as resp:
                    status = getattr(resp, "status_code", 0)
                    location = (resp.headers.get("Location") or "").strip() if hasattr(resp, "headers") else ""
                    if status in (301, 302, 303, 307, 308) and location:
                        next_url = urljoin(current_url, location)
                        if not common.is_safe_remote_url(next_url):
                            raise ValueError("短链重定向到不安全的目标地址")
                        if _is_rejected_redirect_target(next_url):
                            return url
                        current_url = next_url
                    else:
                        return current_url
        return current_url
    except (ValueError, common.TaskCancelledError):
        raise
    except Exception:
        return url


def _is_douyin_note_url(url):
    lower = (url or "").lower()
    return "/note/" in lower or "/slides/" in lower or "share/note/" in lower


def _is_bilibili_dynamic_url(url):
    lower = (url or "").lower()
    return "/opus/" in lower or "t.bilibili.com" in lower or "/dynamic/" in lower


def _ensure_native_lib_env(ffmpeg_path):
    lib_dir = os.path.dirname(os.path.abspath(ffmpeg_path))
    env = os.environ.copy()
    existing = env.get("LD_LIBRARY_PATH", "")
    parts = [p for p in existing.split(":") if p]
    if lib_dir not in parts:
        new_ld = f"{lib_dir}:{existing}" if existing else lib_dir
        env["LD_LIBRARY_PATH"] = new_ld
        # Propagate to child processes spawned by yt-dlp (libffmpeg.so / libffprobe.so)
        os.environ["LD_LIBRARY_PATH"] = new_ld
    return env


def _verify_ffmpeg(ffmpeg_path):
    if not ffmpeg_path or not isinstance(ffmpeg_path, str):
        return False
    with _FFMPEG_CACHE_LOCK:
        if ffmpeg_path in _FFMPEG_VERIFY_CACHE:
            return _FFMPEG_VERIFY_CACHE[ffmpeg_path]

    ok = False
    if os.path.isfile(ffmpeg_path):
        try:
            env = _ensure_native_lib_env(ffmpeg_path)
            proc = subprocess.run(
                [ffmpeg_path, "-version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=5,
                check=False,
            )
            ok = proc.returncode == 0
        except Exception:
            ok = False

    with _FFMPEG_CACHE_LOCK:
        _FFMPEG_VERIFY_CACHE[ffmpeg_path] = ok
    return ok


def _resolve_quickjs_path(ffmpeg_path="", qjs_path=""):
    if qjs_path and isinstance(qjs_path, str) and os.path.isfile(qjs_path):
        return qjs_path
    if ffmpeg_path and isinstance(ffmpeg_path, str):
        sibling = os.path.join(os.path.dirname(os.path.abspath(ffmpeg_path)), "libqjs.so")
        if os.path.isfile(sibling):
            return sibling
    return ""


def _verify_quickjs(qjs_path):
    if not qjs_path or not isinstance(qjs_path, str):
        return False
    with _FFMPEG_CACHE_LOCK:
        if qjs_path in _QJS_VERIFY_CACHE:
            return _QJS_VERIFY_CACHE[qjs_path]

    ok = False
    if os.path.isfile(qjs_path):
        try:
            proc = subprocess.run(
                [qjs_path, "-e", "print(1+1)"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5,
                check=False,
            )
            ok = proc.returncode == 0 and b"2" in (proc.stdout or b"")
        except Exception:
            ok = False

    with _FFMPEG_CACHE_LOCK:
        _QJS_VERIFY_CACHE[qjs_path] = ok
    return ok


def _clear_output_dir(output_dir):
    if not output_dir or not os.path.isdir(output_dir):
        return
    try:
        for entry in os.listdir(output_dir):
            full_path = os.path.join(output_dir, entry)
            try:
                if os.path.islink(full_path) or os.path.isfile(full_path):
                    os.unlink(full_path)
                elif os.path.isdir(full_path):
                    shutil.rmtree(full_path, ignore_errors=True)
            except OSError:
                continue
    except OSError:
        pass


def _scan_output_files(output_dir, audio_only=False):
    results = []
    if not output_dir or not os.path.isdir(output_dir):
        return results
    for root, dirnames, filenames in os.walk(output_dir, followlinks=False):
        # Prune symlinked directories so walk cannot escape output_dir
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(root, d))]
        for name in sorted(filenames):
            full_path = os.path.join(root, name)
            try:
                if os.path.islink(full_path):
                    continue
                safe_path = common.ensure_within_dir(output_dir, full_path)
                if not os.path.isfile(safe_path) or os.path.getsize(safe_path) <= 0:
                    continue
                classified = common.classify_file(safe_path, audio_only=audio_only)
                if classified is None:
                    continue
                media_type, mime_type = classified
                results.append({
                    "path": safe_path,
                    "type": media_type,
                    "mime_type": mime_type,
                })
            except (OSError, ValueError):
                continue
    return results


def _error_response(platform, message):
    return json.dumps(common.make_error_dict(platform, message), ensure_ascii=False)


def _get_engine_chain(platform, resolved_url, format_id=""):
    fid = (format_id or "").strip()
    if fid == "bestaudio/best" and platform != "DOUYIN":
        return ["ytdlp"]
    if platform == "YOUTUBE":
        return ["ytdlp"]
    if platform in ("X", "INSTAGRAM"):
        return ["gallery", "ytdlp"]
    if platform == "DOUYIN":
        return ["douyin_note", "ytdlp"]
    if platform == "BILIBILI":
        if _is_bilibili_dynamic_url(resolved_url):
            return ["gallery", "ytdlp"]
        return ["ytdlp"]
    return ["ytdlp"]


def _sanitize_format_id_for_engine(engine, format_id, is_fallback=False):
    fid = (format_id or "").strip()
    if engine == "ytdlp":
        cleaned = ytdlp_adapter._sanitize_ytdlp_format_id(fid)
        if is_fallback and cleaned.isdigit():
            # Ignore ambiguous bare numeric IDs when falling back from another adapter
            return ""
        return cleaned
    if engine == "douyin_note":
        if fid.lower().startswith("dy:") or fid == "bestaudio/best":
            return fid
        return ""
    return ""


def _run_parse_engine(engine, url, platform, cookie_file, proxy, ffmpeg_path, cancel_token, qjs_path=""):
    if engine == "gallery":
        return gallery_adapter.parse_gallery(
            url=url,
            platform=platform,
            cookie_file=cookie_file,
            proxy=proxy,
            cancel_token=cancel_token,
        )
    if engine == "douyin_note":
        return douyin_note.parse_note(
            url=url,
            cookie_file=cookie_file,
            proxy=proxy,
            cancel_token=cancel_token,
        )
    return ytdlp_adapter.parse_media(
        url=url,
        platform=platform,
        cookie_file=cookie_file,
        proxy=proxy,
        ffmpeg_path=ffmpeg_path,
        qjs_path=qjs_path,
        cancel_token=cancel_token,
    )


def _run_download_engine(
    engine,
    url,
    output_dir,
    platform,
    cookie_file,
    proxy,
    ffmpeg_path,
    format_id,
    selected_indices,
    progress_callback,
    cancel_token,
    qjs_path="",
):
    if engine == "gallery":
        return gallery_adapter.download_gallery(
            url=url,
            output_dir=output_dir,
            platform=platform,
            cookie_file=cookie_file,
            proxy=proxy,
            selected_indices=selected_indices,
            progress_callback=progress_callback,
            cancel_token=cancel_token,
            ffmpeg_path=ffmpeg_path,
        )
    if engine == "douyin_note":
        return douyin_note.download_note(
            url=url,
            output_dir=output_dir,
            cookie_file=cookie_file,
            proxy=proxy,
            format_id=format_id,
            selected_indices=selected_indices,
            progress_callback=progress_callback,
            cancel_token=cancel_token,
        )
    return ytdlp_adapter.download_media(
        url=url,
        output_dir=output_dir,
        platform=platform,
        cookie_file=cookie_file,
        proxy=proxy,
        ffmpeg_path=ffmpeg_path,
        qjs_path=qjs_path,
        format_id=format_id,
        selected_indices=selected_indices,
        progress_callback=progress_callback,
        cancel_token=cancel_token,
    )


def health_check(ffmpeg_path="", qjs_path=""):
    python_ver = sys.version.split()[0]
    yt_dlp_ver = "未安装"
    gallery_dl_ver = "未安装"
    requests_ver = getattr(requests, "__version__", "Unknown")

    try:
        import yt_dlp.version
        yt_dlp_ver = yt_dlp.version.__version__
    except Exception as exc:
        yt_dlp_ver = f"异常: {common.redact_sensitive_text(str(exc))}"

    try:
        import gallery_dl.version
        gallery_dl_ver = gallery_dl.version.__version__
    except Exception as exc:
        gallery_dl_ver = f"异常: {common.redact_sensitive_text(str(exc))}"

    ffmpeg_ok = _verify_ffmpeg(ffmpeg_path)
    resolved_qjs = _resolve_quickjs_path(ffmpeg_path=ffmpeg_path, qjs_path=qjs_path)
    qjs_ok = _verify_quickjs(resolved_qjs)
    return json.dumps({
        "status": "ok",
        "python_version": python_ver,
        "yt_dlp_version": yt_dlp_ver,
        "gallery_dl_version": gallery_dl_ver,
        "requests_version": requests_ver,
        "ffmpeg_available": ffmpeg_ok,
        "ffmpeg_path": ffmpeg_path if ffmpeg_ok else "",
        "quickjs_available": qjs_ok,
        "quickjs_path": resolved_qjs if qjs_ok else "",
        "error_message": "",
    }, ensure_ascii=False)


def parse(url, platform="", cookie_file="", proxy="", ffmpeg_path="", cancel_token=None, qjs_path=""):
    resolved_platform = (platform or _detect_platform(url)).upper()
    try:
        common.check_cancelled(cancel_token)
        if not common.is_safe_remote_url(url):
            return _error_response(resolved_platform, "已拦截不安全的链接地址（仅允许公开 HTTP/HTTPS 链接）。")

        resolved_url = _resolve_short_url(
            url,
            cookie_file=cookie_file,
            proxy=proxy,
            cancel_token=cancel_token,
        )
        detected_after = _detect_platform(resolved_url)
        if detected_after != "UNKNOWN":
            resolved_platform = detected_after

        verified_ffmpeg = ffmpeg_path if _verify_ffmpeg(ffmpeg_path) else ""
        resolved_qjs = _resolve_quickjs_path(ffmpeg_path=ffmpeg_path, qjs_path=qjs_path)
        verified_qjs = resolved_qjs if _verify_quickjs(resolved_qjs) else ""
        engine_chain = _get_engine_chain(resolved_platform, resolved_url)

        accepted = None
        errors = []
        for engine in engine_chain:
            common.check_cancelled(cancel_token)
            try:
                res = _run_parse_engine(
                    engine=engine,
                    url=resolved_url,
                    platform=resolved_platform,
                    cookie_file=cookie_file,
                    proxy=proxy,
                    ffmpeg_path=verified_ffmpeg,
                    qjs_path=verified_qjs,
                    cancel_token=cancel_token,
                )
            except common.TaskCancelledError:
                raise
            except Exception as exc:
                errors.append(f"{engine}: {common.redact_sensitive_text(str(exc))}")
                continue

            if res and res.get("status") == "ok" and res.get("items"):
                accepted = res
                break
            err = (res or {}).get("error_message") or "解析失败"
            errors.append(f"{engine}: {common.redact_sensitive_text(err)}")

        if not accepted:
            err_msg = " | ".join(e for e in errors if e) or "解析失败，请检查链接或网络代理设置。"
            return _error_response(resolved_platform, err_msg)

        accepted["platform"] = resolved_platform
        accepted["resolved_url"] = resolved_url
        accepted["error_message"] = ""
        return json.dumps(accepted, ensure_ascii=False)
    except common.TaskCancelledError:
        return _error_response(resolved_platform, "解析任务已取消")
    except Exception as exc:
        return _error_response(resolved_platform, f"{exc}\n{traceback.format_exc()}")


def download(
    url,
    output_dir,
    platform="",
    cookie_file="",
    proxy="",
    ffmpeg_path="",
    format_id="",
    selected_indices_json="",
    progress_callback=None,
    cancel_token=None,
    qjs_path="",
):
    resolved_platform = (platform or _detect_platform(url)).upper()
    os.makedirs(output_dir, exist_ok=True)
    common.emit_progress(progress_callback, 2)

    selected_indices = None
    if selected_indices_json:
        try:
            parsed_idx = json.loads(selected_indices_json)
            if isinstance(parsed_idx, list) and len(parsed_idx) > 0:
                selected_indices = [int(i) for i in parsed_idx]
        except Exception:
            selected_indices = None

    try:
        common.check_cancelled(cancel_token)
        if not common.is_safe_remote_url(url):
            return _error_response(resolved_platform, "已拦截不安全的下载链接（仅允许公开 HTTP/HTTPS 链接）。")

        resolved_url = _resolve_short_url(
            url,
            cookie_file=cookie_file,
            proxy=proxy,
            cancel_token=cancel_token,
        )
        detected_after = _detect_platform(resolved_url)
        if detected_after != "UNKNOWN":
            resolved_platform = detected_after

        common.emit_progress(progress_callback, 5)
        verified_ffmpeg = ffmpeg_path if _verify_ffmpeg(ffmpeg_path) else ""
        resolved_qjs = _resolve_quickjs_path(ffmpeg_path=ffmpeg_path, qjs_path=qjs_path)
        verified_qjs = resolved_qjs if _verify_quickjs(resolved_qjs) else ""
        engine_chain = _get_engine_chain(resolved_platform, resolved_url, format_id=format_id)
        audio_only = (format_id or "").strip() in ("bestaudio/best", "dy:bgm_audio")

        accepted_result = None
        accepted_files = []
        errors = []

        for idx, engine in enumerate(engine_chain):
            common.check_cancelled(cancel_token)
            if idx > 0:
                # Always wipe stale/partial files from failed primary adapter before fallback
                _clear_output_dir(output_dir)

            adapter_format_id = _sanitize_format_id_for_engine(
                engine=engine,
                format_id=format_id,
                is_fallback=(idx > 0),
            )

            try:
                res = _run_download_engine(
                    engine=engine,
                    url=resolved_url,
                    output_dir=output_dir,
                    platform=resolved_platform,
                    cookie_file=cookie_file,
                    proxy=proxy,
                    ffmpeg_path=verified_ffmpeg,
                    qjs_path=verified_qjs,
                    format_id=adapter_format_id,
                    selected_indices=selected_indices,
                    progress_callback=progress_callback,
                    cancel_token=cancel_token,
                )
            except common.TaskCancelledError:
                raise
            except Exception as exc:
                errors.append(f"{engine}: {common.redact_sensitive_text(str(exc))}")
                _clear_output_dir(output_dir)
                continue

            files = _scan_output_files(output_dir, audio_only=audio_only)
            if res and res.get("status") == "ok" and files:
                accepted_result = res
                accepted_files = files
                break

            err = (res or {}).get("error_message") or "未获取到可保存的媒体文件"
            errors.append(f"{engine}: {common.redact_sensitive_text(err)}")
            _clear_output_dir(output_dir)

        if not accepted_result or not accepted_files:
            _clear_output_dir(output_dir)
            err_msg = " | ".join(e for e in errors if e) or "未获取到可保存的媒体文件。"
            return _error_response(resolved_platform, err_msg)

        common.emit_progress(progress_callback, 100)
        file_types = {f["type"] for f in accepted_files}
        if len(file_types) > 1:
            final_media_type = "MIXED"
        elif file_types == {"IMAGE"}:
            final_media_type = "GALLERY"
        elif file_types == {"AUDIO"}:
            final_media_type = "AUDIO"
        else:
            final_media_type = accepted_result.get("media_type") or "VIDEO"

        return json.dumps({
            "status": "ok",
            "platform": resolved_platform,
            "title": accepted_result.get("title", ""),
            "author": accepted_result.get("author", ""),
            "media_type": final_media_type,
            "items": accepted_result.get("items", []),
            "files": accepted_files,
            "error_message": "",
        }, ensure_ascii=False)
    except common.TaskCancelledError:
        _clear_output_dir(output_dir)
        return _error_response(resolved_platform, "下载任务已取消")
    except Exception as exc:
        _clear_output_dir(output_dir)
        return _error_response(resolved_platform, f"{exc}\n{traceback.format_exc()}")
