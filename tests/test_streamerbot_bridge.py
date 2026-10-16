from pathlib import Path
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

import streamerbot_bridge
from streamerbot_bridge import BridgeError, OutboundChatBridge, StreamerBotClient, validate_local_ws_url


class FakeSocket:
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []
        self.closed = False

    def settimeout(self, _value):
        pass

    def recv(self):
        if not self.responses:
            raise RuntimeError("no response")
        return json.dumps(self.responses.pop(0))

    def send(self, value):
        self.sent.append(json.loads(value))

    def close(self):
        self.closed = True


class StreamerBotBridgeTests(unittest.TestCase):
    def test_only_local_websocket_urls_are_allowed(self):
        self.assertEqual(validate_local_ws_url("ws://127.0.0.1:8080/"), "ws://127.0.0.1:8080/")
        self.assertEqual(validate_local_ws_url("ws://localhost:8080/"), "ws://localhost:8080/")
        for value in ("wss://127.0.0.1:8080/", "ws://example.com:8080/", "http://127.0.0.1:8080/"):
            with self.subTest(value=value), self.assertRaises(BridgeError):
                validate_local_ws_url(value)

    def test_probe_requires_named_enabled_action(self):
        sock = FakeSocket([
            {"request": "Hello"},
            {"id": "probe", "status": "ok", "actions": [
                {"id": "a1", "name": "Raphael TikFinity Chat Message", "enabled": True}
            ]},
        ])
        client = StreamerBotClient("ws://127.0.0.1:8080/", "Raphael TikFinity Chat Message")
        with patch.object(streamerbot_bridge, "websocket", SimpleNamespace(create_connection=lambda *args, **kwargs: sock)):
            with patch.object(streamerbot_bridge.uuid, "uuid4", return_value="probe"):
                result = client.probe()
        self.assertTrue(result["ok"])
        self.assertEqual(result["action_id"], "a1")
        self.assertEqual(sock.sent[0]["request"], "GetActions")

    def test_probe_rejects_missing_action(self):
        sock = FakeSocket([{"request": "Hello"}, {"id": "probe", "status": "ok", "actions": []}])
        client = StreamerBotClient("ws://127.0.0.1:8080/", "Missing Action")
        with patch.object(streamerbot_bridge, "websocket", SimpleNamespace(create_connection=lambda *args, **kwargs: sock)):
            with patch.object(streamerbot_bridge.uuid, "uuid4", return_value="probe"):
                with self.assertRaises(BridgeError):
                    client.probe()

    def test_send_message_invokes_action_with_only_message_argument(self):
        sock = FakeSocket([{"request": "Hello"}, {"id": "send", "status": "ok"}])
        client = StreamerBotClient("ws://127.0.0.1:8080/", "Raphael TikFinity Chat Message")
        with patch.object(streamerbot_bridge, "websocket", SimpleNamespace(create_connection=lambda *args, **kwargs: sock)):
            with patch.object(streamerbot_bridge.uuid, "uuid4", return_value="send"):
                client.send_message("  hello\nworld  ")
        request = sock.sent[0]
        self.assertEqual(request["request"], "DoAction")
        self.assertEqual(request["action"], {"name": "Raphael TikFinity Chat Message"})
        self.assertEqual(request["args"], {"message": "hello world"})
        self.assertEqual(set(request["args"]), {"message"})

    def test_outbound_bridge_blocks_messages_until_probe_passes(self):
        settings = {
            "moderation_enabled": True,
            "moderation_streamerbot_ws": "ws://127.0.0.1:8080/",
            "moderation_streamerbot_action": "Raphael TikFinity Chat Message",
        }
        bridge = OutboundChatBridge(settings)
        try:
            callbacks = []
            queued = bridge.enqueue(
                "warning",
                callback=lambda success, error, _context: callbacks.append((success, error)),
            )
            self.assertFalse(queued)
            self.assertFalse(bridge.bridge_verified())
            self.assertIn("Test Bridge", callbacks[0][1])

            fake_client = SimpleNamespace(
                probe=lambda: {
                    "ok": True,
                    "action_id": "a1",
                    "action_name": "Raphael TikFinity Chat Message",
                }
            )
            with patch.object(bridge, "_client", return_value=fake_client):
                result = bridge.probe()
            self.assertTrue(result["ok"])
            self.assertTrue(bridge.bridge_verified())
        finally:
            bridge.close()

    def test_changing_bridge_configuration_requires_a_new_probe(self):
        settings = {
            "moderation_enabled": True,
            "moderation_streamerbot_ws": "ws://127.0.0.1:8080/",
            "moderation_streamerbot_action": "Raphael TikFinity Chat Message",
        }
        bridge = OutboundChatBridge(settings)
        try:
            fake_client = SimpleNamespace(
                probe=lambda: {
                    "ok": True,
                    "action_id": "a1",
                    "action_name": "Raphael TikFinity Chat Message",
                }
            )
            with patch.object(bridge, "_client", return_value=fake_client):
                bridge.probe()
            self.assertTrue(bridge.bridge_verified())

            changed = dict(settings)
            changed["moderation_streamerbot_action"] = "Different Action"
            bridge.update(changed)
            self.assertFalse(bridge.bridge_verified())
        finally:
            bridge.close()

    def test_rejected_action_fails_closed(self):
        sock = FakeSocket([{"request": "Hello"}, {"id": "send", "status": "error", "message": "no"}])
        client = StreamerBotClient("ws://127.0.0.1:8080/", "Raphael TikFinity Chat Message")
        with patch.object(streamerbot_bridge, "websocket", SimpleNamespace(create_connection=lambda *args, **kwargs: sock)):
            with patch.object(streamerbot_bridge.uuid, "uuid4", return_value="send"):
                with self.assertRaises(BridgeError):
                    client.send_message("warning")


if __name__ == "__main__":
    unittest.main()
