import json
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

import douyin_note


class _FakeHtmlResponse:
    def __init__(self, html_bytes, url="https://www.iesdouyin.com/share/note/7345678901234567890/", status_code=200):
        self._bytes = html_bytes
        self.url = url
        self.status_code = status_code
        self.encoding = "utf-8"

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._bytes), chunk_size):
            yield self._bytes[i:i + chunk_size]


class _FakeSession:
    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, url, **kwargs):
        return self._response


class TestDouyinNote(unittest.TestCase):
    def test_raw_decode_handles_nested_braces_and_trailing_scripts(self):
        router_data = {
            "loaderData": {
                "note_(id)/page": {
                    "aweme_detail": {},  # Empty placeholder should be skipped
                    "recommended": {
                        "item_list": [
                            {
                                "aweme_id": "9999999999999999999",
                                "desc": "Wrong recommended note",
                                "images": [{"url_list": ["https://cdn.example.com/wrong.jpg"]}],
                            }
                        ]
                    },
                    "videoInfoRes": {
                        "item_list": [
                            {
                                "aweme_id": "7345678901234567890",
                                "desc": "Target note with } braces and </script> text",
                                "author": {"nickname": "Traveler"},
                                "images": [
                                    {
                                        "url_list": ["https://cdn.example.com/photo1.jpg"],
                                        "width": 1080,
                                        "height": 1440,
                                    }
                                ],
                            }
                        ]
                    },
                }
            }
        }
        html = (
            "<html><head><script>window._ROUTER_DATA = "
            + json.dumps(router_data)
            + "; window.__EXTRA__ = {a: 1};</script></head></html>"
        )
        detail = douyin_note._extract_json_from_html(html, expected_aweme_id="7345678901234567890")
        self.assertIsNotNone(detail)
        self.assertEqual(detail["aweme_id"], "7345678901234567890")
        self.assertIn("Target note", detail["desc"])

    def test_null_music_uri_does_not_crash_and_live_photo_video_extracted(self):
        router_data = {
            "aweme_detail": {
                "aweme_id": "7345678901234567890",
                "desc": "Live Photo Note",
                "author": {"nickname": "Creator"},
                "images": [
                    {
                        "url_list": ["https://cdn.example.com/live1.jpg"],
                        "width": 1080,
                        "height": 1920,
                        "video": {
                            "play_addr": {
                                "url_list": ["https://cdn.example.com/live1.mp4"]
                            }
                        },
                    }
                ],
                "music": {
                    "title": "Silent Track",
                    "play_url": {
                        "uri": None,
                        "url_list": [],
                    },
                },
            }
        }
        html_bytes = (
            "<script>window._ROUTER_DATA = " + json.dumps(router_data) + "</script>"
        ).encode("utf-8")
        fake_session = _FakeSession(_FakeHtmlResponse(html_bytes))

        with mock.patch.object(douyin_note, "_build_douyin_session", return_value=fake_session):
            result = douyin_note.parse_note("https://www.douyin.com/note/7345678901234567890")

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["media_type"], "MIXED")
        types = [item["type"] for item in result["items"]]
        self.assertEqual(types, ["IMAGE", "VIDEO"])
        self.assertEqual(result["items"][0]["format_id"], "dy:img_0")
        self.assertEqual(result["items"][1]["format_id"], "dy:live_0")
        self.assertEqual(result["items"][1]["url"], "https://cdn.example.com/live1.mp4")

    def test_read_bounded_html_enforces_size_cap(self):
        oversized = b"A" * 2048
        fake_session = _FakeSession(_FakeHtmlResponse(oversized))
        text = douyin_note._read_bounded_html(
            fake_session,
            "https://www.douyin.com/note/123456",
            max_bytes=512,
        )
        self.assertEqual(len(text), 512)

    def test_parse_douyin_video_extracts_no_watermark_qualities_cover_duration_and_bgm(self):
        router_data = {
            "loaderData": {
                "video_(id)/page": {
                    "videoInfoRes": {
                        "item_list": [
                            {
                                "aweme_id": "7401234567890123456",
                                "desc": "航拍新疆赛里木湖日出",
                                "duration": 18400,
                                "author": {"nickname": "风景摄影师"},
                                "video": {
                                    "width": 1080,
                                    "height": 1920,
                                    "origin_cover": {
                                        "url_list": ["https://p3-sign.douyinpic.com/cover.jpeg"]
                                    },
                                    "play_addr": {
                                        "uri": "v0200fg10000abcdef123456",
                                        "url_list": [
                                            "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200fg10000abcdef123456&ratio=720p&line=0"
                                        ],
                                    },
                                    "bit_rate": [
                                        {
                                            "bit_rate": 1500000,
                                            "is_h264": 1,
                                            "play_addr": {
                                                "width": 720,
                                                "height": 1280,
                                                "data_size": 5242880,
                                                "url_list": [
                                                    "https://v26.douyinvod.com/playwm/720.mp4"
                                                ],
                                            },
                                        },
                                        {
                                            "bit_rate": 4200000,
                                            "is_h264": 1,
                                            "play_addr": {
                                                "width": 1080,
                                                "height": 1920,
                                                "data_size": 12582912,
                                                "url_list": [
                                                    "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200fg10000abcdef123456&ratio=1080p&line=0",
                                                    "https://v3.douyinvod.com/mirror/1080.mp4",
                                                ],
                                            },
                                        },
                                    ],
                                },
                                "music": {
                                    "title": "清晨钢琴曲",
                                    "play_url": {
                                        "url_list": ["https://sf3-cdn.douyinstatic.com/bgm.mp3"]
                                    },
                                },
                            }
                        ]
                    }
                }
            }
        }
        html_bytes = (
            "<script>window._ROUTER_DATA = " + json.dumps(router_data) + "</script>"
        ).encode("utf-8")
        fake_session = _FakeSession(
            _FakeHtmlResponse(
                html_bytes,
                url="https://www.iesdouyin.com/share/video/7401234567890123456/",
            )
        )

        with mock.patch.object(douyin_note, "_build_douyin_session", return_value=fake_session):
            result = douyin_note.parse_note("https://www.douyin.com/video/7401234567890123456")

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["platform"], "DOUYIN")
        self.assertEqual(result["media_type"], "VIDEO")
        self.assertEqual(result["duration"], 18)
        self.assertEqual(result["thumbnail"], "https://p3-sign.douyinpic.com/cover.jpeg")
        self.assertEqual(len(result["items"]), 3)
        # First item is 1080p no-watermark
        self.assertEqual(result["items"][0]["type"], "VIDEO")
        self.assertEqual(result["items"][0]["format_id"], "dy:vid_0")
        self.assertIn("1080p", result["items"][0]["quality"])
        self.assertIn("/play/", result["items"][0]["url"])
        self.assertNotIn("/playwm/", result["items"][0]["url"])
        # Second item is 720p no-watermark
        self.assertEqual(result["items"][1]["format_id"], "dy:vid_1")
        self.assertIn("720p", result["items"][1]["quality"])
        # Third item is BGM audio
        self.assertEqual(result["items"][2]["type"], "AUDIO")
        self.assertEqual(result["items"][2]["format_id"], "dy:bgm_audio")
        # Internal mirror list must not leak into public JSON
        self.assertNotIn("_candidate_urls", result["items"][0])

    def test_download_douyin_video_respects_format_id_and_uses_mirror_fallback(self):
        router_data = {
            "aweme_detail": {
                "aweme_id": "7409999999999999999",
                "desc": "测试视频镜像回退",
                "author": {"nickname": "Tester"},
                "video": {
                    "width": 1080,
                    "height": 1920,
                    "play_addr": {
                        "url_list": [
                            "https://cdn1.douyinvod.com/playwm/fail.mp4",
                            "https://cdn2.douyinvod.com/playwm/ok.mp4",
                        ]
                    },
                },
                "music": {
                    "title": "BGM",
                    "play_url": {"url_list": ["https://cdn.douyinstatic.com/bgm.mp3"]},
                },
            }
        }
        html_bytes = (
            "<script>window._ROUTER_DATA = " + json.dumps(router_data) + "</script>"
        ).encode("utf-8")

        class _MediaResp:
            def __init__(self, body, content_type="video/mp4", url="https://cdn.example.com/v.mp4"):
                self._body = body
                self.headers = {"Content-Type": content_type, "Content-Length": str(len(body))}
                self.url = url
                self.status_code = 200
                self.encoding = "utf-8"

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size=65536):
                yield self._body

        visited_urls = []

        class _RoutingSession:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def get(self, url, **kwargs):
                visited_urls.append(url)
                if "iesdouyin.com" in url or "douyin.com" in url:
                    return _FakeHtmlResponse(
                        html_bytes,
                        url="https://www.iesdouyin.com/share/video/7409999999999999999/",
                    )
                if "cdn1.douyinvod.com" in url:
                    # Simulate anti-bot HTML returned with HTTP 200
                    return _MediaResp(b"<html>captcha</html>", content_type="text/html", url=url)
                if "cdn2.douyinvod.com" in url:
                    return _MediaResp(b"\x00\x00\x00\x18ftypmp42video", content_type="video/mp4", url=url)
                if "bgm.mp3" in url:
                    return _MediaResp(b"ID3audio-bytes", content_type="audio/mpeg", url=url)
                raise RuntimeError(f"Unexpected URL {url}")

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.object(douyin_note, "_build_douyin_session", return_value=_RoutingSession()):
                res = douyin_note.download_note(
                    url="https://www.douyin.com/video/7409999999999999999",
                    output_dir=tmpdir,
                    format_id="dy:vid_0",
                )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["media_type"], "VIDEO")
            files = os.listdir(tmpdir)
            self.assertEqual(files, ["douyin_video_001.mp4"])
            # First tried cdn1 (/play/), rejected HTML, then succeeded on cdn2 (/play/)
            self.assertIn("https://cdn1.douyinvod.com/play/fail.mp4", visited_urls)
            self.assertIn("https://cdn2.douyinvod.com/play/ok.mp4", visited_urls)

        # Verify audio-only extraction via dy:bgm_audio downloads only the audio track
        with tempfile.TemporaryDirectory() as tmpdir_audio:
            with mock.patch.object(douyin_note, "_build_douyin_session", return_value=_RoutingSession()):
                res_audio = douyin_note.download_note(
                    url="https://www.douyin.com/video/7409999999999999999",
                    output_dir=tmpdir_audio,
                    format_id="dy:bgm_audio",
                )
            self.assertEqual(res_audio["status"], "ok")
            self.assertEqual(res_audio["media_type"], "AUDIO")
            self.assertEqual(os.listdir(tmpdir_audio), ["douyin_video_001.mp3"])


if __name__ == "__main__":
    unittest.main()
