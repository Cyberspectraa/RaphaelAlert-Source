"""v4.52 StreamStage/TikFinity compatibility contract."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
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
