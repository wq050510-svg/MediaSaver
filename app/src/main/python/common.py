import ipaddress
import os
import re
import socket
from http.cookiejar import MozillaCookieJar
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
)

VIDEO_MIME_MAP = {
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/x-m4v",
    ".flv": "video/x-flv",
    ".ts": "video/mp2t",
}

IMAGE_MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".heic": "image/heic",
    ".avif": "image/avif",
}

AUDIO_MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
}

EXT_MIME_MAP = {
    **VIDEO_MIME_MAP,
    **IMAGE_MIME_MAP,
    **AUDIO_MIME_MAP,
}

_DISALLOWED_EXTS = {
    "part",
    "ytdl",
    "temp",
    "tmp",
    "json",
    "txt",
    "html",
    "htm",
    "xml",
    "vtt",
    "srt",
    "ass",
    "lrc",
    "m3u8",
    "mpd",
    "log",
    "php",
    "js",
    "css",
    "sh",
    "bat",
    "exe",
    "so",
    "apk",
}

_EXT_PATTERN = re.compile(r"^[a-z0-9]{1,8}$")

# Redaction patterns for credentials, auth/cookie headers, and sensitive tokens
_RE_PROXY_CREDS = re.compile(r"://[^\s/@]+@")
_RE_AUTH_HEADER = re.compile(
    r"""(?i)(['"]?(?:proxy-)?authorization['"]?\s*[:=]\s*['"]?)(?:(?:basic|bearer|digest|token)\s+)?[^'"\r\n,}\]]+"""
)
_RE_COOKIE_HEADER = re.compile(
    r"""(?i)(['"]?(?:set-)?cookie['"]?\s*[:=]\s*['"]?)[^'"\r\n}\]]+"""
)
_RE_SENSITIVE_KV = re.compile(
    r"""(?i)\b(access_token|refresh_token|auth_token|id_token|api_key|apikey|sessionid|session_id|csrftoken|password|passwd|secret|proxy_pass|SESSDATA|bili_jct|ct0)\s*([=:])\s*['"]?[^\s&;,'"}\]]+"""
)
_RE_BEARER_TOKEN = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9\-._~+/=]{6,}")


class TaskCancelledError(Exception):
    """Raised when a parse or download task is cancelled via cancel_token."""


def emit_progress(callback, pct):
    if callback is None:
        return
    try:
        clamped = max(0, min(100, int(pct)))
        if hasattr(callback, "onProgress"):
            callback.onProgress(clamped)
        elif callable(callback):
            callback(clamped)
    except Exception:
        pass


def is_cancelled(cancel_token):
    if cancel_token is None:
        return False
    try:
        if hasattr(cancel_token, "isCancelled"):
            return bool(cancel_token.isCancelled())
        if hasattr(cancel_token, "is_cancelled"):
            return bool(cancel_token.is_cancelled())
        if callable(cancel_token):
            return bool(cancel_token())
    except Exception:
        return False
    return False


def check_cancelled(cancel_token):
    if is_cancelled(cancel_token):
        raise TaskCancelledError("任务已取消")


def redact_sensitive_text(text):
    if not text:
        return ""
    result = str(text)
    result = _RE_PROXY_CREDS.sub("://***@", result)
    result = _RE_AUTH_HEADER.sub(r"\1***", result)
    result = _RE_COOKIE_HEADER.sub(r"\1***", result)
    result = _RE_SENSITIVE_KV.sub(r"\1\2***", result)
    result = _RE_BEARER_TOKEN.sub(r"\1 ***", result)
    return result


def make_error_dict(platform, error_message, media_type="VIDEO"):
    return {
        "status": "error",
        "platform": platform or "UNKNOWN",
        "title": "",
        "author": "",
        "media_type": media_type,
        "items": [],
        "files": [],
        "error_message": redact_sensitive_text(str(error_message or "")),
    }


def _parse_ip_literal(host):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Handle decimal/octal/hex/shorthand IPv4 (e.g. 127.1, 2130706433, 0x7f000001)
        try:
            packed = socket.inet_aton(host)
            ip = ipaddress.IPv4Address(packed)
        except OSError:
            return None

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_safe_remote_url(url):
    if not url or not isinstance(url, str):
        return False
    stripped = url.strip()
    if not stripped or any(ch.isspace() or ord(ch) < 0x20 for ch in stripped):
        return False

    try:
        parsed = urlparse(stripped)
        _ = parsed.port  # Validates numeric port range if specified
    except ValueError:
        return False

    if (parsed.scheme or "").lower() not in ("http", "https"):
        return False

    host = (parsed.hostname or "").strip().rstrip(".").lower()
    if not host:
        return False

    if (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
        or host.endswith(".home.arpa")
    ):
        return False

    ip = _parse_ip_literal(host)
    if ip is not None:
        if (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
            or not ip.is_global
        ):
            return False

    return True


def build_session(proxy="", cookie_file="", referer=None, user_agent=MOBILE_UA):
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=2,
        status=3,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "HEAD", "OPTIONS"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    headers = {"User-Agent": user_agent or MOBILE_UA}
    if referer:
        headers["Referer"] = referer
    session.headers.update(headers)

    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})

    if cookie_file and os.path.isfile(cookie_file):
        try:
            jar = MozillaCookieJar()
            jar.load(cookie_file, ignore_discard=True, ignore_expires=True)
            session.cookies.update(jar)
        except Exception:
            pass

    return session


def sanitize_ext(ext, default="mp4"):
    cleaned_default = (default or "mp4").strip().lower().lstrip(".")
    if not _EXT_PATTERN.fullmatch(cleaned_default) or cleaned_default in _DISALLOWED_EXTS:
        cleaned_default = "mp4"

    if not ext or not isinstance(ext, str):
        return cleaned_default

    cleaned = ext.strip().lower().lstrip(".")
    if not _EXT_PATTERN.fullmatch(cleaned) or cleaned in _DISALLOWED_EXTS:
        return cleaned_default
    return cleaned


def ensure_within_dir(output_dir, dest_path):
    base = os.path.realpath(output_dir)
    target = os.path.realpath(dest_path)
    try:
        common = os.path.commonpath([base, target])
    except ValueError as exc:
        raise ValueError(f"目标路径超出输出目录: {dest_path}") from exc
    if common != base or target == base:
        raise ValueError(f"目标路径超出输出目录: {dest_path}")
    return target


def classify_file(path, audio_only=False):
    ext = os.path.splitext(path or "")[1].lower()
    if ext == ".webm" and audio_only:
        return "AUDIO", "audio/webm"
    if ext in VIDEO_MIME_MAP:
        return "VIDEO", VIDEO_MIME_MAP[ext]
    if ext in IMAGE_MIME_MAP:
        return "IMAGE", IMAGE_MIME_MAP[ext]
    if ext in AUDIO_MIME_MAP:
        return "AUDIO", AUDIO_MIME_MAP[ext]
    return None


def detect_image_ext(content_type="", url="", first_bytes=b""):
    data = first_bytes or b""
    if data:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if data.startswith((b"GIF87a", b"GIF89a")):
            return "gif"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "webp"
        if data.startswith(b"\xff\xd8\xff"):
            return "jpg"
        if len(data) >= 12 and data[4:8] == b"ftyp":
            brands = data[8:24].lower()
            if b"avif" in brands or b"avis" in brands:
                return "avif"
            if any(tag in brands for tag in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1")):
                return "heic"

    ct = (content_type or "").split(";")[0].strip().lower()
    if "webp" in ct:
        return "webp"
    if "png" in ct:
        return "png"
    if "gif" in ct:
        return "gif"
    if "avif" in ct:
        return "avif"
    if "heic" in ct or "heif" in ct:
        return "heic"
    if "jpeg" in ct or "jpg" in ct:
        return "jpg"

    if url:
        path_ext = os.path.splitext(urlparse(url).path)[1].lower().lstrip(".")
        if path_ext == "jpeg":
            return "jpg"
        if path_ext in ("jpg", "png", "webp", "gif", "heic", "avif"):
            return path_ext

    return "jpg"


def download_stream_to_file(
    session,
    url,
    dest_path,
    timeout=60,
    cancel_token=None,
    progress_cb=None,
    headers=None,
    ext_resolver=None,
    output_dir=None,
    reject_html=False,
):
    check_cancelled(cancel_token)
    if not is_safe_remote_url(url):
        raise ValueError("已拦截不安全的下载链接")

    if output_dir:
        dest_path = ensure_within_dir(output_dir, dest_path)

    part_path = f"{dest_path}.part"
    try:
        with session.get(url, headers=headers, stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            final_url = getattr(resp, "url", None) or url
            if final_url and not is_safe_remote_url(final_url):
                raise ValueError("下载重定向到不安全的目标地址")

            raw_len = (resp.headers.get("Content-Length") or "").strip()
            expected_len = int(raw_len) if raw_len.isdigit() else 0
            content_encoding = (resp.headers.get("Content-Encoding") or "").strip().lower()
            content_type = resp.headers.get("Content-Type") or ""
            ct_mime = content_type.split(";")[0].strip().lower()
            if reject_html and ct_mime in ("text/html", "application/xhtml+xml"):
                raise IOError(f"服务器返回了网页而非媒体文件 (Content-Type: {ct_mime})")

            written = 0
            first_bytes = b""
            with open(part_path, "wb") as fp:
                for chunk in resp.iter_content(chunk_size=65536):
                    check_cancelled(cancel_token)
                    if not chunk:
                        continue
                    if len(first_bytes) < 64:
                        needed = 64 - len(first_bytes)
                        first_bytes += chunk[:needed]
                        if reject_html and written == 0:
                            prefix = first_bytes.lstrip().lower()
                            if prefix.startswith((b"<!doctype html", b"<html", b"<head", b"<script")):
                                raise IOError("下载内容为 HTML 网页而非有效媒体流")
                    fp.write(chunk)
                    written += len(chunk)
                    if progress_cb is not None:
                        try:
                            progress_cb(written, expected_len)
                        except Exception:
                            pass

            check_cancelled(cancel_token)
            if written <= 0:
                raise IOError("下载内容为空 (0 bytes)")
            if not content_encoding and expected_len > 0 and written < expected_len:
                raise IOError(f"下载不完整: 预期 {expected_len} 字节，实际 {written} 字节")

        final_dest = dest_path
        if ext_resolver is not None:
            default_ext = os.path.splitext(dest_path)[1].lstrip(".") or "bin"
            detected_ext = sanitize_ext(
                ext_resolver(content_type, final_url, first_bytes),
                default=default_ext,
            )
            stem = os.path.splitext(dest_path)[0]
            candidate = f"{stem}.{detected_ext}"
            final_dest = ensure_within_dir(output_dir, candidate) if output_dir else candidate

        os.replace(part_path, final_dest)
        return final_dest
    except BaseException:
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except OSError:
            pass
        raise
