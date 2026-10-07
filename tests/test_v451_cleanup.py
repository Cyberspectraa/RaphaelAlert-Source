"""v4.51 cleanup contract: retired code must stay retired."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "raphael" / "app.py"
ALWAYS_ON = ROOT / "raphael" / "always_on.py"
SEED_SETTINGS = ROOT / "config" / "settings.json"


class V451CleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = APP.read_text(encoding="utf-8")
        cls.always_on = ALWAYS_ON.read_text(encoding="utf-8")
        cls.settings = SEED_SETTINGS.read_text(encoding="utf-8")

    def test_v451_is_the_cleanup_baseline(self):
        self.assertIn('VERSION = "4.51.0"', self.app)

    def test_auto_start_can_only_be_retired_not_enabled(self):
        self.assertIn("retire_windows_autostart", self.app)
        self.assertIn("retire_windows_autostart", self.always_on)
        for retired in (
            "WindowsStartupManager",
            "--install-startup",
            "--remove-startup",
            "--startup-delay",
            "SetValueEx",
            "repair_if_needed",
            "startup_entry_command",
        ):
            with self.subTest(retired=retired):
                self.assertNotIn(retired, self.app)
                self.assertNotIn(retired, self.always_on)

    def test_old_registration_identifiers_exist_only_for_cleanup(self):
        for identifier in (
            "RaphaelAI Background",
            "RaphaelAI",
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            "RaphaelAI-Background.vbs",
        ):
            with self.subTest(identifier=identifier):
                self.assertIn(identifier, self.always_on)

    def test_seed_settings_have_no_windows_autostart_preference(self):
        lowered = self.settings.lower()
        self.assertNotIn('"autostart"', lowered)
        self.assertNotIn('"auto_start"', lowered)
        self.assertNotIn('"run_at_startup"', lowered)


if __name__ == "__main__":
    unittest.main()
