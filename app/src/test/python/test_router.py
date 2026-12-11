import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

PYTHON_SRC = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "main", "python")
)
if PYTHON_SRC not in sys.path:
    sys.path.insert(0, PYTHON_SRC)


def _ensure_optional_engine_stubs():
    if "yt_dlp" not in sys.modules:
        yt_dlp_mod = types.ModuleType("yt_dlp")
        yt_dlp_utils = types.ModuleType("yt_dlp.utils")

        class _DownloadCancelled(Exception):
            pass

        class _StubYoutubeDL:
            def __init__(self, opts=None):
                self.opts = opts or {}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, url, download=False):
                return {}

        yt_dlp_utils.DownloadCancelled = _DownloadCancelled
        yt_dlp_mod.utils = yt_dlp_utils
        yt_dlp_mod.YoutubeDL = _StubYoutubeDL
        sys.modules["yt_dlp"] = yt_dlp_mod
        sys.modules["yt_dlp.utils"] = yt_dlp_utils

    if "gallery_dl" not in sys.modules:
        gdl_mod = types.ModuleType("gallery_dl")
        gdl_config = types.ModuleType("gallery_dl.config")
        gdl_job = types.ModuleType("gallery_dl.job")
        _store = {}

        def _clear():
            _store.clear()

        def _set(path, key, value):
            _store[(tuple(path), key)] = value

        gdl_config._store = _store
        gdl_config.clear = _clear
        gdl_config.set = _set

        class _StubDataJob:
            def __init__(self, url, file=None):
                self.url = url
                self.data = []

            def run(self):
                return 0

        class _StubDownloadJob:
            def __init__(self, url):
                self.url = url

            def run(self):
                return 0

        gdl_job.DataJob = _StubDataJob
        gdl_job.DownloadJob = _StubDownloadJob
        gdl_mod.config = gdl_config
        gdl_mod.job = gdl_job
        sys.modules["gallery_dl"] = gdl_mod
        sys.modules["gallery_dl.config"] = gdl_config
        sys.modules["gallery_dl.job"] = gdl_job


_ensure_optional_engine_stubs()

import common
import gallery_adapter
import router
import ytdlp_adapter


class _FakeRedirectResponse:
    def __init__(self, status_code, location=""):
        self.status_code = status_code
        self.headers = {"Location": location} if location else {}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeRedirectSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.visited = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, url, **kwargs):
        self.visited.append(url)
        return self._responses.pop(0)


class TestRouterAndAdapters(unittest.TestCase):
    def setUp(self):
        router._FFMPEG_VERIFY_CACHE.clear()
        router._QJS_VERIFY_CACHE.clear()

    def test_detect_platform_includes_bili2233_and_aliases(self):
        self.assertEqual(router._detect_platform("https://bili2233.cn/abc123"), "BILIBILI")
        self.assertEqual(router._detect_platform("https://www.bili2233.cn/abc123"), "BILIBILI")
        self.assertEqual(router._detect_platform("https://b23.tv/AbCdEf"), "BILIBILI")
        self.assertEqual(router._detect_platform("https://v.douyin.com/xyz/"), "DOUYIN")
        self.assertEqual(router._detect_platform("https://www.fxtwitter.com/u/status/1"), "X")
        self.assertEqual(router._detect_platform("https://www.ddinstagram.com/p/abc/"), "INSTAGRAM")
        self.assertEqual(router._detect_platform("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "YOUTUBE")
        self.assertEqual(router._detect_platform("https://youtu.be/dQw4w9WgXcQ?si=abc"), "YOUTUBE")
        self.assertEqual(router._detect_platform("https://music.youtube.com/watch?v=dQw4w9WgXcQ"), "YOUTUBE")
        self.assertEqual(router._detect_platform("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"), "YOUTUBE")

    def test_engine_chain_for_youtube_and_douyin_video(self):
        self.assertEqual(
            router._get_engine_chain("YOUTUBE", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
            ["ytdlp"],
        )
        self.assertEqual(
            router._get_engine_chain("DOUYIN", "https://www.douyin.com/video/7401234567890123456"),
            ["douyin_note", "ytdlp"],
        )
        self.assertEqual(
            router._get_engine_chain("DOUYIN", "https://www.douyin.com/video/7401234567890123456", format_id="dy:bgm_audio"),
            ["douyin_note", "ytdlp"],
        )
        self.assertEqual(router._sanitize_format_id_for_engine("douyin_note", "dy:vid_0"), "dy:vid_0")
        self.assertEqual(router._sanitize_format_id_for_engine("douyin_note", "dy:bgm_audio"), "dy:bgm_audio")
        self.assertEqual(router._sanitize_format_id_for_engine("douyin_note", "bestaudio/best"), "bestaudio/best")
        self.assertEqual(router._sanitize_format_id_for_engine("douyin_note", "137+140"), "")
        self.assertEqual(router._sanitize_format_id_for_engine("ytdlp", "dy:vid_0"), "")

    def test_ytdlp_adapter_youtube_quality_extraction_and_client_fallback(self):
        attempts = []

        class _RetryYouTubeYDL:
            def __init__(self, opts):
                self.opts = opts
                attempts.append(opts)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, url, download=False):
                if len(attempts) == 1:
                    raise RuntimeError("Sign in to confirm you're not a bot")
                return {
                    "title": "4K Nature Demo",
                    "uploader": "DemoChannel",
                    "duration": 245,
                    "thumbnail": "https://i.ytimg.com/vi/abc123/maxresdefault.jpg",
                    "webpage_url": url,
                    "formats": [
                        {"format_id": "313", "vcodec": "vp9", "acodec": "none", "height": 2160, "fps": 60, "tbr": 18000, "ext": "webm"},
                        {"format_id": "299", "vcodec": "avc1.64002a", "acodec": "none", "height": 1080, "fps": 60, "tbr": 4500, "ext": "mp4"},
                        {"format_id": "248", "vcodec": "vp9", "acodec": "none", "height": 1080, "fps": 30, "tbr": 5000, "ext": "webm"},
                        {"format_id": "22", "vcodec": "avc1", "acodec": "mp4a", "height": 720, "fps": 30, "tbr": 1500, "ext": "mp4"},
                        {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "tbr": 128, "ext": "m4a"},
                        {"format_id": "251", "vcodec": "none", "acodec": "opus", "tbr": 160, "ext": "webm"},
                    ],
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            fake_ffmpeg = os.path.join(tmpdir, "libffmpeg.so")
            with open(fake_ffmpeg, "wb") as fp:
                fp.write(b"fake")

            with mock.patch.object(ytdlp_adapter.yt_dlp, "YoutubeDL", _RetryYouTubeYDL):
                parsed = ytdlp_adapter.parse_media(
                    url="https://www.youtube.com/watch?v=abc123",
                    platform="YOUTUBE",
                    ffmpeg_path=fake_ffmpeg,
                )

        self.assertEqual(parsed["status"], "ok")
        self.assertEqual(parsed["platform"], "YOUTUBE")
        self.assertEqual(parsed["duration"], 245)
        self.assertEqual(len(attempts), 2)
        # First attempt should not override User-Agent with MOBILE_UA for YouTube
        self.assertNotIn("http_headers", attempts[0])
        self.assertIn("format_sort", attempts[0])
        # Second retry attempt should include YouTube fallback player_client args
        self.assertIn("youtube", attempts[1].get("extractor_args", {}))
        qualities = [item["quality"] for item in parsed["items"]]
        self.assertTrue(any("4K" in q for q in qualities))
        self.assertTrue(any("1080p60" in q for q in qualities))
        self.assertTrue(any("仅提取音频 (M4A)" == q for q in qualities))
        # 1080p should prefer H.264 format_id 299 + m4a audio over vp9 248
        item_1080 = next(i for i in parsed["items"] if "1080p60" in i["quality"])
        self.assertTrue(item_1080["format_id"].startswith("299+bestaudio[ext=m4a]"))

    def test_verify_quickjs_and_cookie_aware_youtube_fallback_clients(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_qjs = os.path.join(tmpdir, "libqjs.so")
            fake_cookie = os.path.join(tmpdir, "youtube.txt")
            with open(fake_qjs, "wb") as fp:
                fp.write(b"fake-qjs")
            with open(fake_cookie, "w", encoding="utf-8") as fp:
                fp.write("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1999999999\tSID\tabc\n")

            fake_proc = mock.Mock(returncode=0, stdout=b"2\n")
            with mock.patch("subprocess.run", return_value=fake_proc) as run_mock:
                self.assertTrue(router._verify_quickjs(fake_qjs))
                self.assertTrue(router._verify_quickjs(fake_qjs))
                self.assertEqual(run_mock.call_count, 1)

            opts, _ = ytdlp_adapter._build_common_opts(
                platform="YOUTUBE",
                cookie_file=fake_cookie,
                qjs_path=fake_qjs,
                youtube_fallback_clients=True,
            )
            self.assertEqual(opts["js_runtimes"], {"quickjs": {"path": fake_qjs}})
            self.assertEqual(opts["cookiefile"], fake_cookie)
            clients = opts["extractor_args"]["youtube"]["player_client"]
            # Cookie-authenticated fallback must prioritize cookie-capable clients (not android_vr)
            self.assertIn("tv_downgraded", clients)
            self.assertNotIn("android_vr", clients)

    def test_resolve_short_url_blocks_ssrf_redirect(self):
        fake_session = _FakeRedirectSession([
            _FakeRedirectResponse(302, "http://127.0.0.1:8080/internal-admin")
        ])
        with mock.patch("common.build_session", return_value=fake_session):
            with self.assertRaises(ValueError):
                router._resolve_short_url("https://b23.tv/evil")

    def test_resolve_short_url_rejects_login_redirect_keeps_original(self):
        original = "https://v.douyin.com/test123/"
        for target in (
            "https://www.douyin.com/passport/web/login/",
            "https://www.instagram.com/accounts/login/?next=/p/abc/",
            "https://x.com/i/flow/login",
            "https://www.douyin.com/verify/captcha",
            "https://www.douyin.com/",
        ):
            with self.subTest(target=target):
                fake_session = _FakeRedirectSession([_FakeRedirectResponse(302, target)])
                with mock.patch("common.build_session", return_value=fake_session):
                    resolved = router._resolve_short_url(original)
                self.assertEqual(resolved, original)

    def test_resolve_short_url_follows_valid_redirect(self):
        fake_session = _FakeRedirectSession([
            _FakeRedirectResponse(302, "https://www.bilibili.com/video/BV1GJ411x7h7"),
            _FakeRedirectResponse(200),
        ])
        with mock.patch("common.build_session", return_value=fake_session):
            resolved = router._resolve_short_url("https://b23.tv/valid")
        self.assertEqual(resolved, "https://www.bilibili.com/video/BV1GJ411x7h7")

    def test_fallback_clears_output_dir_and_isolates_format_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            captured_ytdlp_kwargs = {}

            def fake_gallery_download(**kwargs):
                # Simulate partial stray file left behind by failing gallery-dl
                with open(os.path.join(tmpdir, "partial_corrupt.jpg"), "wb") as fp:
                    fp.write(b"partial-data")
                return common.make_error_dict("X", "gallery-dl failed with proxy http://u:p@127.0.0.1:7890")

            def fake_ytdlp_download(**kwargs):
                captured_ytdlp_kwargs.update(kwargs)
                # output_dir MUST have been cleared before fallback ran!
                self.assertEqual(os.listdir(tmpdir), [])
                with open(os.path.join(tmpdir, "final_video.mp4"), "wb") as fp:
                    fp.write(b"valid-mp4-bytes")
                return {
                    "status": "ok",
                    "platform": "X",
                    "title": "Clean Video",
                    "author": "alice",
                    "media_type": "VIDEO",
                    "items": [],
                    "error_message": "",
                }

            with (
                mock.patch.object(gallery_adapter, "download_gallery", side_effect=fake_gallery_download),
                mock.patch.object(ytdlp_adapter, "download_media", side_effect=fake_ytdlp_download),
            ):
                raw_json = router.download(
                    url="https://x.com/alice/status/123456",
                    output_dir=tmpdir,
                    platform="X",
                    format_id="gdl:0",
                )

            payload = json.loads(raw_json)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(captured_ytdlp_kwargs["format_id"], "")
            self.assertEqual(len(payload["files"]), 1)
            self.assertTrue(payload["files"][0]["path"].endswith("final_video.mp4"))

    def test_partial_file_on_adapter_error_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            def fake_ytdlp_fail_with_file(**kwargs):
                with open(os.path.join(tmpdir, "stray.mp4"), "wb") as fp:
                    fp.write(b"incomplete")
                return common.make_error_dict("BILIBILI", "HTTP 500 via http://user:secret@127.0.0.1:7890")

            with mock.patch.object(ytdlp_adapter, "download_media", side_effect=fake_ytdlp_fail_with_file):
                raw_json = router.download(
                    url="https://www.bilibili.com/video/BV1GJ411x7h7",
                    output_dir=tmpdir,
                    platform="BILIBILI",
                )

            payload = json.loads(raw_json)
            self.assertEqual(payload["status"], "error")
            self.assertEqual(payload["files"], [])
            self.assertNotIn("user:secret", payload["error_message"])
            self.assertEqual(os.listdir(tmpdir), [])

    def test_audio_only_webm_classified_as_audio(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            def fake_ytdlp_audio(**kwargs):
                with open(os.path.join(tmpdir, "track.webm"), "wb") as fp:
                    fp.write(b"opus-webm-data")
                return {
                    "status": "ok",
                    "platform": "BILIBILI",
                    "title": "Audio Track",
                    "author": "musician",
                    "media_type": "AUDIO",
                    "items": [],
                    "error_message": "",
                }

            with mock.patch.object(ytdlp_adapter, "download_media", side_effect=fake_ytdlp_audio):
                raw_json = router.download(
                    url="https://www.bilibili.com/video/BV1GJ411x7h7",
                    output_dir=tmpdir,
                    platform="BILIBILI",
                    format_id="bestaudio/best",
                )

            payload = json.loads(raw_json)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["media_type"], "AUDIO")
            self.assertEqual(payload["files"][0]["type"], "AUDIO")
            self.assertEqual(payload["files"][0]["mime_type"], "audio/webm")

    def test_scan_output_files_skips_symlinks_and_non_media(self):
        with tempfile.TemporaryDirectory() as tmpdir, tempfile.TemporaryDirectory() as outside_dir:
            valid_mp4 = os.path.join(tmpdir, "clip.mp4")
            with open(valid_mp4, "wb") as fp:
                fp.write(b"video-data")
            with open(os.path.join(tmpdir, "subs.vtt"), "wb") as fp:
                fp.write(b"WEBVTT")
            with open(os.path.join(tmpdir, "empty.mp4"), "wb") as fp:
                pass

            secret_file = os.path.join(outside_dir, "secret.mp4")
            with open(secret_file, "wb") as fp:
                fp.write(b"sensitive")
            link_path = os.path.join(tmpdir, "escape.mp4")
            symlink_created = False
            try:
                os.symlink(secret_file, link_path)
                symlink_created = True
            except OSError:
                # Windows without Developer Mode may forbid symlink creation; test still validates non-media skip
                pass

            scanned = router._scan_output_files(tmpdir)
            names = [os.path.basename(f["path"]) for f in scanned]
            self.assertEqual(names, ["clip.mp4"])
            if symlink_created:
                self.assertNotIn("escape.mp4", names)

    def test_verify_ffmpeg_caches_probe_and_degrades_on_broken_binary(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_bin = os.path.join(tmpdir, "libffmpeg.so")
            with open(fake_bin, "wb") as fp:
                fp.write(b"not-a-real-elf")

            fake_proc = mock.Mock(returncode=0)
            with mock.patch("subprocess.run", return_value=fake_proc) as run_mock:
                self.assertTrue(router._verify_ffmpeg(fake_bin))
                self.assertTrue(router._verify_ffmpeg(fake_bin))
                self.assertEqual(run_mock.call_count, 1)
                passed_env = run_mock.call_args.kwargs.get("env") or {}
                self.assertIn(os.path.abspath(tmpdir), passed_env.get("LD_LIBRARY_PATH", ""))

            router._FFMPEG_VERIFY_CACHE.clear()
            with mock.patch("subprocess.run", side_effect=OSError("Exec format error")):
                self.assertFalse(router._verify_ffmpeg(fake_bin))

    def test_ytdlp_adapter_does_not_preempt_instagram_p_video_and_wires_playlist_items(self):
        captured_opts = {}

        class _RecordingYDL:
            def __init__(self, opts):
                captured_opts.update(opts)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, url, download=False):
                return {"title": "IG Reel", "uploader": "creator"}

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch.object(ytdlp_adapter.yt_dlp, "YoutubeDL", _RecordingYDL),
                mock.patch.object(ytdlp_adapter, "_extract_instagram_post_raw") as raw_ig_mock,
            ):
                res = ytdlp_adapter.download_media(
                    url="https://www.instagram.com/p/C9aBcDeFgHi/",
                    output_dir=tmpdir,
                    platform="INSTAGRAM",
                    format_id="gdl:0",
                    selected_indices=[0, 2],
                )

            self.assertEqual(res["status"], "ok")
            raw_ig_mock.assert_not_called()
            self.assertEqual(captured_opts["playlistend"], 30)
            self.assertEqual(captured_opts["noplaylist"], False)
            self.assertEqual(captured_opts["playlist_items"], "1,3")
            # Foreign gdl:0 must be ignored
            self.assertNotIn("gdl:0", captured_opts["format"])

    def test_gallery_adapter_detects_ytdl_and_hls_urls_and_namespaces_format_id(self):
        class _FakeHlsDataJob:
            def __init__(self, url, file=None):
                self.data = [
                    (2, {"description": "HLS Video", "author": {"name": "tester"}}),
                    (3, "ytdl:https://video.twimg.com/ext_tw_video/1/pl.m3u8", {"extension": "m3u8"}),
                ]

            def run(self):
                return 0

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.object(gallery_adapter.gdl_job, "DataJob", _FakeHlsDataJob):
                res = gallery_adapter.download_gallery(
                    url="https://x.com/tester/status/999",
                    output_dir=tmpdir,
                    platform="X",
                )
            self.assertEqual(res["status"], "error")
            self.assertIn("yt-dlp", res["error_message"])

        class _FakeImgDataJob:
            def __init__(self, url, file=None):
                self.data = [
                    (2, {"description": "Photo Set", "author": {"name": "photographer"}}),
                    (3, "https://pbs.twimg.com/media/1.jpg", {"extension": "jpg", "width": 1080, "height": 1350}),
                ]

            def run(self):
                return 0

        with mock.patch.object(gallery_adapter.gdl_job, "DataJob", _FakeImgDataJob):
            parsed = gallery_adapter.parse_gallery(
                url="https://x.com/photographer/status/1000",
                platform="X",
            )
        self.assertEqual(parsed["status"], "ok")
        self.assertEqual(parsed["items"][0]["format_id"], "gdl:0")


if __name__ == "__main__":
    unittest.main()
