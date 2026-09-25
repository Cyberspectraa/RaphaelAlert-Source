"""v4.50 app integration contract for user profiles and neutral UI appearance."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "raphael" / "app.py"


class V450AppIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = APP.read_text(encoding="utf-8")

    def test_app_is_v450_and_uses_profile_store_for_settings_and_twitch_login(self):
        self.assertIn('VERSION = "4.50.0"', self.text)
        self.assertIn("from profiles import ProfileStore", self.text)
        self.assertIn("PROFILE_STORE.active_settings_path()", self.text)
        self.assertIn("PROFILE_STORE.active_credentials_path()", self.text)
        self.assertNotIn('CredentialStore(DATA_DIR / "twitch_oauth.dpapi")', self.text)

    def test_gui_exposes_user_profile_and_global_appearance_controls(self):
        for token in (
            "USER PROFILE",
            "New Profile",
            "Duplicate",
            "Rename",
            "Delete",
            "ASSISTANT PERSONA",
            "Default",
            "Raphael",
            "Hyperactive Robot",
            "APPEARANCE",
            "Light",
            "Dark",
            "System",
            "switch_user_profile",
            "set_application_theme",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.text)

    def test_assistant_persona_is_saved_per_user_profile(self):
        self.assertIn('"assistant_persona": "default"', self.text)
        self.assertIn("persona_id_from_label(self.persona_var.get())", self.text)
        self.assertIn("persona_label(self.settings)", self.text)
        self.assertIn("voice_preferences(self.settings)", self.text)
        self.assertIn("pace_offset(self.settings)", self.text)

    def test_old_stream_profile_wording_is_disambiguated(self):
        self.assertIn('text="Stream preset"', self.text)
        self.assertIn("Choose stream preset automatically from live viewer count", self.text)
        self.assertNotIn('text="Profile", style="Card.TLabel"', self.text)

    def test_header_uses_active_profile_name_instead_of_hardcoded_raphael(self):
        self.assertIn("self.active_user_profile", self.text)
        self.assertIn("self.profile_title_var", self.text)
        self.assertNotIn('text="RAPHAEL", style="Title.TLabel"', self.text)


if __name__ == "__main__":
    unittest.main()
