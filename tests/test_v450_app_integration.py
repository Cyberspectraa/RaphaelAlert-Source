"""Current app integration contract for single-user personas and UI appearance."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "raphael" / "app.py"
PERSONAS = ROOT / "raphael" / "personas.py"


class V450AppIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = APP.read_text(encoding="utf-8")
        cls.personas = PERSONAS.read_text(encoding="utf-8")

    def test_app_is_v451_and_returns_to_single_user_storage(self):
        self.assertIn('VERSION = "4.51.0"', self.text)
        self.assertIn("from single_user_state import SingleUserState", self.text)
        self.assertIn('CredentialStore(DATA_DIR / "twitch_oauth.dpapi")', self.text)
        self.assertNotIn("ProfileStore", self.text)
        self.assertNotIn("PROFILE_STORE", self.text)
        self.assertNotIn("active_user_profile", self.text)

    def test_gui_exposes_personas_and_global_appearance_controls(self):
        for token in (
            "ASSISTANT PERSONA",
            "Apply Persona",
            "APPEARANCE",
            "Light",
            "Dark",
            "System",
            "set_application_theme",
            "persona_choices()",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.text)
        for persona_label in ("Default", "Raphael", "Hyperactive Robot"):
            with self.subTest(persona=persona_label):
                self.assertIn(f'"label": "{persona_label}"', self.personas)
        for retired in (
            "USER PROFILE",
            "Switch Profile",
            "New Profile",
            "Duplicate",
            "Rename",
            "Delete",
        ):
            with self.subTest(retired=retired):
                self.assertNotIn(retired, self.text)

    def test_assistant_persona_is_saved_in_single_user_settings(self):
        self.assertIn('"assistant_persona": "default"', self.text)
        self.assertIn("persona_id_from_label(self.persona_var.get())", self.text)
        self.assertIn("persona_label(self.settings)", self.text)
        self.assertIn("voice_preferences(self.settings)", self.text)
        self.assertIn("pace_offset(self.settings)", self.text)

    def test_old_stream_profile_wording_is_disambiguated(self):
        self.assertIn('text="Stream preset"', self.text)
        self.assertIn("Choose stream preset automatically from live viewer count", self.text)
        self.assertNotIn('text="Profile", style="Card.TLabel"', self.text)

    def test_header_tracks_persona_not_user_profile(self):
        self.assertIn("self.persona_title_var", self.text)
        self.assertIn("persona_label(self.settings).upper()", self.text)
        self.assertNotIn("self.profile_title_var", self.text)


if __name__ == "__main__":
    unittest.main()
