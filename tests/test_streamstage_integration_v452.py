"""v4.52 StreamStage/TikFinity compatibility contract."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))
import app

APP = (ROOT / "raphael" / "app.py").read_text(encoding="utf-8")
BRIDGE = (ROOT / "raphael" / "streamstage_bridge.py").read_text(encoding="utf-8")


class StreamStageIntegrationTests(unittest.TestCase):
    def test_app_is_v452_and_imports_streamstage_transport(self):
        self.assertIn('VERSION = "4.52.0"', APP)
        self.assertIn("from streamstage_bridge import StreamStageBridge, StreamStageError", APP)

    def test_streamstage_is_auto_detected_before_tikfinity_fallback(self):
        streamstage_probe = APP.index("StreamStageBridge(timeout=0.45)")
        websocket_fallback = APP.index("self._run_tikfinity_socket(url)")
        self.assertLess(streamstage_probe, websocket_fallback)
        self.assertIn("except StreamStageError", APP)
        self.assertIn("websocket.create_connection(url, timeout=5)", APP)

    def test_existing_ui_still_calls_the_bridge_tikfinity(self):
        self.assertIn('self.connection_var = tk.StringVar(value="TikFinity: OFFLINE")', APP)
        self.assertIn('self.connection_var.set(f"TikFinity: {value}")', APP)
        self.assertIn('text="Reconnect TikFinity"', APP)
        self.assertNotIn('text="Reconnect StreamStage"', APP)
        self.assertNotIn('"StreamStage: OFFLINE"', APP)

    def test_streamstage_reuses_existing_event_pipeline(self):
        self.assertIn('external["_raphael_source"] = "tikfinity"', APP)
        self.assertIn('external["_raphael_transport"]', APP)
        self.assertIn('self._handle_bridge_event(event, data, "streamstage")', APP)
        for event in ("follow", "gift", "member", "roomUser"):
            with self.subTest(event=event):
                self.assertIn(f'"{event}"', BRIDGE)

    def test_health_diagnostics_allow_streamstage_without_legacy_websocket(self):
        self.assertIn("streamstage_available = False", APP)
        self.assertIn('"neither StreamStage nor websocket-client is available"', APP)
        self.assertIn('"local compatibility source"', APP)
        self.assertNotIn(
            'automatic preparation is enabled but websocket-client is unavailable',
            APP,
        )

    def test_raw_streamstage_gift_payload_needs_no_schema_rewrite(self):
        user, gift, count = app.parse_event(
            "gift",
            {
                "user": {"uniqueId": "viewer", "nickname": "Viewer"},
                "gift": {"name": "Rose", "giftType": 1},
                "repeatCount": 4,
                "repeatEnd": True,
            },
        )
        self.assertEqual(user, "Viewer")
        self.assertEqual(gift, "Rose")
        self.assertEqual(count, 4)
        meta = app.gift_event_meta({
            "user": {"uniqueId": "viewer"},
            "gift": {"name": "Rose", "giftType": 1},
            "repeatEnd": True,
        })
        self.assertTrue(meta["streakable"])
        self.assertTrue(meta["repeat_end"])

    def test_bridge_never_reads_streamstage_files_or_credentials(self):
        lowered = BRIDGE.lower()
        for forbidden in (
            "%appdata%",
            "settings.json",
            "open(",
            "authorization:",
            "sessionid",
            "ms_token",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, lowered)


if __name__ == "__main__":
    unittest.main()
