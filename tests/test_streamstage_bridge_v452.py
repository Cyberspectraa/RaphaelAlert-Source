from pathlib import Path
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

from streamstage_bridge import (
    StreamStageBridge,
    StreamStageError,
    decode_streamstage_event,
    validate_streamstage_base,
)


class _StreamStageHandler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def do_GET(self):
        if self.path == "/api/health":
            body = json.dumps({"ok": True, "app": "StreamStage", "version": "0.test"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/api/events":
            body = (
                'event: state\n'
                'data: {"state":{"connection":"connected"}}\n\n'
                'event: live-event\n'
                'data: {"event":"gift","data":{"uniqueId":"viewer","giftName":"Rose"}}\n\n'
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(404)
        self.end_headers()


class StreamStageBridgeTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _StreamStageHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_bridge_is_localhost_only(self):
        self.assertEqual(
            validate_streamstage_base("http://127.0.0.1:7788"),
            "http://127.0.0.1:7788",
        )
        for value in (
            "https://127.0.0.1:7788",
            "http://example.com:7788",
            "http://127.0.0.1:7788/api/events",
            "http://user:pass@127.0.0.1:7788",
        ):
            with self.subTest(value=value), self.assertRaises(StreamStageError):
                validate_streamstage_base(value)

    def test_health_probe_requires_real_streamstage_identity(self):
        bridge = StreamStageBridge(self.base)
        result = bridge.probe()
        self.assertTrue(result["ok"])
        self.assertEqual(result["app"], "StreamStage")
        self.assertEqual(result["version"], "0.test")

    def test_sse_live_event_maps_to_existing_raphael_contract(self):
        bridge = StreamStageBridge(self.base)
        bridge.probe()
        stop = threading.Event()
        event, data = next(bridge.events(stop))
        stop.set()
        bridge.close()
        self.assertEqual(event, "gift")
        self.assertEqual(data["uniqueId"], "viewer")
        self.assertEqual(data["giftName"], "Rose")

    def test_direct_and_wrapped_frames_are_supported(self):
        self.assertEqual(
            decode_streamstage_event("follow", {"uniqueId": "abc"}),
            ("follow", {"uniqueId": "abc"}),
        )
        self.assertEqual(
            decode_streamstage_event(
                "streamstage-live-event",
                {"type": "roomUser", "payload": {"viewerCount": 12}},
            ),
            ("roomUser", {"viewerCount": 12}),
        )
        self.assertIsNone(decode_streamstage_event("state", {"ok": True}))
        self.assertIsNone(decode_streamstage_event("chat", {"comment": "hello"}))


if __name__ == "__main__":
    unittest.main()
