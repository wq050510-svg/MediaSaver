import os
import sys
import tempfile
import unittest
from unittest import mock

PYTHON_SRC = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "main", "python")
)
if PYTHON_SRC not in sys.path:
    sys.path.insert(0, PYTHON_SRC)

import common


class _FakeResponse:
    def __init__(self, chunks, headers=None, url="https://cdn.example.com/file.bin", status_code=200):
        self._chunks = chunks
        self.headers = headers or {}
        self.url = url
        self.status_code = status_code

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=65536):
        for c in self._chunks:
            yield c


class _FakeSession:
    def __init__(self, response):
        self._response = response

    def get(self, url, **kwargs):
        return self._response


class TestCommon(unittest.TestCase):
    def test_is_safe_remote_url_allows_public_http_https(self):
        self.assertTrue(common.is_safe_remote_url("https://www.bilibili.com/video/BV1GJ411x7h7"))
        self.assertTrue(common.is_safe_remote_url("http://v.douyin.com/iRNB8x9K/"))
        self.assertTrue(common.is_safe_remote_url("https://8.8.8.8/media.mp4"))

    def test_is_safe_remote_url_blocks_ssrf_targets_and_bad_schemes(self):
        unsafe = [
            "",
            "file:///etc/passwd",
            "ftp://example.com/file.mp4",
            "javascript:alert(1)",
            "http://localhost/admin",
            "http://sub.localhost:8080/",
            "http://printer.local/",
            "http://127.0.0.1:7890/",
            "http://127.1/secret",
            "http://2130706433/secret",
            "http://0x7f000001/secret",
            "http://10.0.0.1/internal",
            "http://192.168.1.1/router",
            "http://172.16.5.4/private",
            "http://169.254.169.254/latest/meta-data/",
            "http://0.0.0.0/",
            "http://224.0.0.1/",
            "http://240.0.0.1/",
            "http://[::1]:8080/",
            "http://[fc00::1]/",
            "http://[fe80::1]/",
            "http://[::ffff:127.0.0.1]/",
        ]
        for url in unsafe:
            with self.subTest(url=url):
                self.assertFalse(common.is_safe_remote_url(url))

    def test_redact_sensitive_text(self):
        raw = (
            "ProxyError: Cannot connect to http://alice:s3cr3tPass@127.0.0.1:7890 "
            "or socks5h://bob:p4ss@10.0.0.2:1080\n"
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secret\n"
            "Cookie: SESSDATA=topsecretcookie; csrftoken=abcd1234\n"
            "query access_token=myToken999&foo=bar"
        )
        redacted = common.redact_sensitive_text(raw)
        self.assertNotIn("alice:s3cr3tPass", redacted)
        self.assertNotIn("bob:p4ss", redacted)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", redacted)
        self.assertNotIn("topsecretcookie", redacted)
        self.assertNotIn("myToken999", redacted)
        self.assertIn("http://***@127.0.0.1:7890", redacted)
        self.assertIn("socks5h://***@10.0.0.2:1080", redacted)

    def test_classify_file_media_and_audio_webm_and_non_media_skip(self):
        self.assertEqual(common.classify_file("/tmp/a.mp4"), ("VIDEO", "video/mp4"))
        self.assertEqual(common.classify_file("/tmp/a.mkv"), ("VIDEO", "video/x-matroska"))
        self.assertEqual(common.classify_file("/tmp/a.webm", audio_only=False), ("VIDEO", "video/webm"))
        self.assertEqual(common.classify_file("/tmp/a.webm", audio_only=True), ("AUDIO", "audio/webm"))
        self.assertEqual(common.classify_file("/tmp/a.webp"), ("IMAGE", "image/webp"))
        self.assertEqual(common.classify_file("/tmp/a.heic"), ("IMAGE", "image/heic"))
        self.assertEqual(common.classify_file("/tmp/a.avif"), ("IMAGE", "image/avif"))
        self.assertEqual(common.classify_file("/tmp/a.opus"), ("AUDIO", "audio/opus"))
        self.assertEqual(common.classify_file("/tmp/a.flac"), ("AUDIO", "audio/flac"))

        for non_media in (".vtt", ".srt", ".m3u8", ".html", ".xml", ".part", ".json", ".txt"):
            with self.subTest(ext=non_media):
                self.assertIsNone(common.classify_file(f"/tmp/file{non_media}"))

    def test_sanitize_ext_and_ensure_within_dir(self):
        self.assertEqual(common.sanitize_ext(".MP4"), "mp4")
        self.assertEqual(common.sanitize_ext("webp"), "webp")
        self.assertEqual(common.sanitize_ext("part", default="mp4"), "mp4")
        self.assertEqual(common.sanitize_ext("json", default="jpg"), "jpg")
        self.assertEqual(common.sanitize_ext("../../evil", default="mp4"), "mp4")
        self.assertEqual(common.sanitize_ext("too_long_extension", default="jpg"), "jpg")

        with tempfile.TemporaryDirectory() as tmpdir:
            inside = os.path.join(tmpdir, "video.mp4")
            self.assertEqual(common.ensure_within_dir(tmpdir, inside), os.path.realpath(inside))
            with self.assertRaises(ValueError):
                common.ensure_within_dir(tmpdir, os.path.join(tmpdir, "..", "escape.mp4"))
            with self.assertRaises(ValueError):
                common.ensure_within_dir(tmpdir, tmpdir)

    def test_detect_image_ext_magic_and_headers(self):
        self.assertEqual(common.detect_image_ext(first_bytes=b"\x89PNG\r\n\x1a\nrest"), "png")
        self.assertEqual(common.detect_image_ext(first_bytes=b"RIFF\x00\x00\x00\x00WEBPvp8"), "webp")
        self.assertEqual(common.detect_image_ext(first_bytes=b"GIF89a..."), "gif")
        self.assertEqual(common.detect_image_ext(first_bytes=b"\xff\xd8\xff\xe0"), "jpg")
        self.assertEqual(common.detect_image_ext(first_bytes=b"\x00\x00\x00\x18ftypavif\x00\x00"), "avif")
        self.assertEqual(common.detect_image_ext(first_bytes=b"\x00\x00\x00\x18ftypheic\x00\x00"), "heic")
        self.assertEqual(common.detect_image_ext(content_type="image/webp; charset=utf-8"), "webp")
        self.assertEqual(common.detect_image_ext(url="https://cdn.example.com/pic.png?w=100"), "png")
        self.assertEqual(common.detect_image_ext(), "jpg")

    def test_download_stream_to_file_atomic_and_part_cleanup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = os.path.join(tmpdir, "img.jpg")
            png_bytes = b"\x89PNG\r\n\x1a\n" + b"12345678"
            session = _FakeSession(
                _FakeResponse(
                    chunks=[png_bytes[:8], png_bytes[8:]],
                    headers={"Content-Length": str(len(png_bytes)), "Content-Type": "image/png"},
                )
            )
            final_path = common.download_stream_to_file(
                session=session,
                url="https://cdn.example.com/pic",
                dest_path=dest,
                ext_resolver=common.detect_image_ext,
                output_dir=tmpdir,
            )
            self.assertTrue(final_path.endswith("img.png"))
            self.assertTrue(os.path.isfile(final_path))
            self.assertFalse(os.path.exists(dest + ".part"))

            # Truncated Content-Length should fail AND remove .part file
            bad_dest = os.path.join(tmpdir, "truncated.mp4")
            truncated_session = _FakeSession(
                _FakeResponse(
                    chunks=[b"abc"],
                    headers={"Content-Length": "100"},
                )
            )
            with self.assertRaises(IOError):
                common.download_stream_to_file(
                    session=truncated_session,
                    url="https://cdn.example.com/video.mp4",
                    dest_path=bad_dest,
                    output_dir=tmpdir,
                )
            self.assertFalse(os.path.exists(bad_dest))
            self.assertFalse(os.path.exists(bad_dest + ".part"))

    def test_download_stream_to_file_respects_cancel_token(self):
        calls = {"n": 0}

        class _Token:
            def isCancelled(self):
                calls["n"] += 1
                return calls["n"] >= 3

        with tempfile.TemporaryDirectory() as tmpdir:
            dest = os.path.join(tmpdir, "video.mp4")
            session = _FakeSession(
                _FakeResponse(chunks=[b"chunk1", b"chunk2", b"chunk3"], headers={"Content-Length": "18"})
            )
            with self.assertRaises(common.TaskCancelledError):
                common.download_stream_to_file(
                    session=session,
                    url="https://cdn.example.com/video.mp4",
                    dest_path=dest,
                    cancel_token=_Token(),
                    output_dir=tmpdir,
                )
            self.assertFalse(os.path.exists(dest))
            self.assertFalse(os.path.exists(dest + ".part"))

    def test_download_stream_to_file_rejects_html_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest1 = os.path.join(tmpdir, "vid1.mp4")
            html_ct_session = _FakeSession(
                _FakeResponse(
                    chunks=[b"<html><body>verify</body></html>"],
                    headers={"Content-Type": "text/html; charset=utf-8"},
                )
            )
            with self.assertRaises(IOError):
                common.download_stream_to_file(
                    session=html_ct_session,
                    url="https://cdn.example.com/vid1.mp4",
                    dest_path=dest1,
                    output_dir=tmpdir,
                    reject_html=True,
                )
            self.assertFalse(os.path.exists(dest1))
            self.assertFalse(os.path.exists(dest1 + ".part"))

            dest2 = os.path.join(tmpdir, "vid2.mp4")
            html_body_session = _FakeSession(
                _FakeResponse(
                    chunks=[b"  <!DOCTYPE html><html>blocked</html>"],
                    headers={"Content-Type": "application/octet-stream"},
                )
            )
            with self.assertRaises(IOError):
                common.download_stream_to_file(
                    session=html_body_session,
                    url="https://cdn.example.com/vid2.mp4",
                    dest_path=dest2,
                    output_dir=tmpdir,
                    reject_html=True,
                )
            self.assertFalse(os.path.exists(dest2))
            self.assertFalse(os.path.exists(dest2 + ".part"))

    def test_build_session_context_manager(self):
        with common.build_session(
            proxy="http://127.0.0.1:7890",
            cookie_file="",
            referer="https://x.com/",
        ) as session:
            self.assertEqual(session.proxies["https"], "http://127.0.0.1:7890")
            self.assertEqual(session.headers["Referer"], "https://x.com/")
            self.assertEqual(session.headers["User-Agent"], common.MOBILE_UA)


if __name__ == "__main__":
    unittest.main()
