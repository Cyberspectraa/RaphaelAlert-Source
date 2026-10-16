"""v4.52 Live Guardian integration and safety contract."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "raphael" / "app.py"
GUARDIAN = ROOT / "raphael" / "live_guardian.py"
BRIDGE = ROOT / "raphael" / "streamerbot_bridge.py"
SEED = ROOT / "config" / "settings.json"


class LiveGuardianIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = APP.read_text(encoding="utf-8")
        cls.guardian = GUARDIAN.read_text(encoding="utf-8")
        cls.bridge = BRIDGE.read_text(encoding="utf-8")
        cls.seed = SEED.read_text(encoding="utf-8")

    def test_feature_is_opt_in_and_v452(self):
        self.assertIn('VERSION = "4.52.0"', self.app)
        self.assertIn('"moderation_enabled": False', self.app)
        self.assertIn('"moderation_enabled": false', self.seed.lower())

    def test_chat_is_observed_outside_speech_pipeline(self):
        self.assertIn('event in ("chat", "member") and self.moderation_cb is not None', self.app)
        self.assertIn("self._on_tikfinity_guardian", self.app)
        self.assertIn("self.guardian.handle_event(event, data)", self.app)
        self.assertNotIn('self.callback("chat"', self.app)

    def test_ui_exposes_explicit_guardian_controls(self):
        for token in (
            '("guardian", "Guardian")',
            "Allow Raphael to send moderation warnings to my TikTok LIVE chat",
            "Reset Session Warnings",
            "Test Bridge",
            "Send LIVE Test Message",
            "Copy Streamer.bot C# Action",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.app)

    def test_human_moderator_keeps_final_mute_decision(self):
        self.assertIn("Please mute them if appropriate", self.guardian)
        self.assertNotIn("mute_user(", self.guardian)
        self.assertNotIn("ban_user(", self.guardian)
        self.assertNotIn("delete_comment(", self.guardian)

    def test_outbound_bridge_is_local_only_and_has_no_tiktok_login(self):
        self.assertIn('host not in {"127.0.0.1", "localhost", "::1"}', self.bridge)
        self.assertIn('"request": "DoAction"', self.bridge)
        self.assertIn('"args": {"message": cleaned}', self.bridge)
        lowered = self.bridge.lower()
        for forbidden in ("tiktok password", "sessionid", "tt_chain_token", "ms_token"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, lowered)

    def test_guardian_output_is_rate_limited_and_can_be_stopped(self):
        self.assertIn('"moderation_outbound_gap_seconds": 15.0', self.app)
        self.assertIn("max(15.0, min(60.0", self.bridge)
        self.assertIn("Live Guardian was disabled before delivery", self.bridge)

    def test_three_warning_limit_is_fixed_in_engine(self):
        self.assertIn("_WARNING_LIMIT = 3", self.guardian)
        self.assertIn("Warning 3/3", self.guardian)
        self.assertIn("escalation pending", self.guardian.lower())


if __name__ == "__main__":
    unittest.main()
