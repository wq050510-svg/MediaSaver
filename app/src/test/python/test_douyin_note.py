import json
import os
import sys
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


if __name__ == "__main__":
    unittest.main()
