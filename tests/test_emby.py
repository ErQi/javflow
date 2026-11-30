"""Emby 客户端的测试（本地假服务器，不访问真实 Emby）。"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from javflow.emby import EmbyClient, EmbyError


class FakeEmbyState:
    def __init__(self) -> None:
        self.scan_start = "T0"
        self.scan_state = "Idle"
        self.scan_polls_left = 0
        self.refresh_calls = 0
        self.persons = [
            {"Id": "1", "Name": "八掛うみ", "ImageTags": {"Primary": "x"}},
            {"Id": "2", "Name": "三上悠亜", "ImageTags": {}},
            {"Id": "3", "Name": "共演者", "ImageTags": {}},
        ]
        self.page_size = 2
        self.uploaded: list[tuple[str, bytes, str]] = []


class FakeHandler(BaseHTTPRequestHandler):
    state: FakeEmbyState

    def log_message(self, *args) -> None:  # 静默
        return

    def _send(self, payload, code: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/Library/VirtualFolders":
            self._send(
                [
                    {"Name": "小电影", "Locations": [r"G:\电影\小电影"], "ItemId": "493"},
                    {"Name": "电影", "Locations": [r"D:\电影"], "ItemId": "5"},
                ]
            )
        elif parsed.path == "/ScheduledTasks":
            if self.state.scan_polls_left > 0:
                self.state.scan_polls_left -= 1
                state = "Running"
            else:
                state = self.state.scan_state
            self._send(
                [
                    {
                        "Key": "RefreshLibrary",
                        "State": state,
                        "LastExecutionResult": {"StartTimeUtc": self.state.scan_start},
                    }
                ]
            )
        elif parsed.path == "/Persons":
            start = int(query.get("StartIndex", ["0"])[0])
            page = self.state.persons[start : start + self.state.page_size]
            self._send({"Items": page, "TotalRecordCount": len(self.state.persons)})
        else:
            self._send({"error": "not found"}, code=404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/Library/Refresh":
            self.state.refresh_calls += 1
            self.state.scan_start = "T1"
            self.state.scan_polls_left = 1
            self._send({})
        elif parsed.path.endswith("/Images/Primary"):
            length = int(self.headers.get("Content-Length") or 0)
            self.state.uploaded.append(
                (parsed.path.split("/")[2], self.rfile.read(length), self.headers.get("Content-Type"))
            )
            self._send({})
        else:
            self._send({"error": "not found"}, code=404)


class EmbyClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = FakeEmbyState()
        handler = type("Handler", (FakeHandler,), {"state": self.state})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host = f"http://127.0.0.1:{self.server.server_address[1]}/"
        self.client = EmbyClient(host, "k", timeout=5)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_find_library_by_path(self) -> None:
        library = self.client.find_library(Path(r"G:\电影\小电影"))
        self.assertEqual(library.id, "493")
        self.assertEqual(library.name, "小电影")

    def test_find_library_missing_raises(self) -> None:
        with self.assertRaises(EmbyError):
            self.client.find_library(Path(r"X:\不存在"))

    def test_persons_pagination_and_images(self) -> None:
        people = self.client.persons("493")
        self.assertEqual([p.name for p in people], ["八掛うみ", "三上悠亜", "共演者"])
        self.assertTrue(people[0].has_image)
        self.assertFalse(people[1].has_image)

    def test_wait_refresh_completed(self) -> None:
        result = self.client.wait_refresh(timeout=5, grace=2, poll=0.05)
        self.assertEqual(result, "completed")
        self.assertEqual(self.state.refresh_calls, 1)

    def test_wait_refresh_idle_when_no_new_scan(self) -> None:
        self.state.scan_start = "T0"
        original = self.client.trigger_refresh
        self.client.trigger_refresh = lambda: None  # 不触发，模拟 Emby 未排队新扫描
        try:
            result = self.client.wait_refresh(timeout=2, grace=0.2, poll=0.05)
        finally:
            self.client.trigger_refresh = original
        self.assertEqual(result, "idle")

    def test_wait_refresh_timeout_when_running_forever(self) -> None:
        self.state.scan_start = "T1"
        self.state.scan_polls_left = 10_000
        # 不触发新扫描，避免假服务器把状态重置为“扫描完成”
        original = self.client.trigger_refresh
        self.client.trigger_refresh = lambda: None
        try:
            result = self.client.wait_refresh(timeout=1, grace=1, poll=0.05)
        finally:
            self.client.trigger_refresh = original
        self.assertEqual(result, "timeout")

    def test_http_error_raises(self) -> None:
        client = EmbyClient(self.client.host, "k", timeout=5)
        with self.assertRaises(EmbyError):
            client._request("/Library/DoesNotExist")

    def test_upload_person_image_posts_base64(self) -> None:
        self.client.upload_person_image("368", b"fake-jpeg-bytes")
        self.assertEqual(len(self.state.uploaded), 1)
        person_id, body, content_type = self.state.uploaded[0]
        self.assertEqual(person_id, "368")
        self.assertEqual(content_type, "image/jpeg")
        import base64

        self.assertEqual(base64.b64decode(body), b"fake-jpeg-bytes")

    def test_upload_empty_image_raises(self) -> None:
        with self.assertRaises(EmbyError):
            self.client.upload_person_image("1", b"")


if __name__ == "__main__":
    unittest.main()
