"""Contract tests for official Windows voice setup."""
import base64
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

import windows_voice_setup as setup


class WindowsVoiceSetupTests(unittest.TestCase):
    def test_uses_official_uk_text_to_speech_capability(self):
        self.assertEqual(
            setup.UK_TTS_CAPABILITY,
            "Language.TextToSpeech~~~en-GB~0.0.1.0",
        )

    def test_elevated_install_uses_add_windows_capability(self):
        script = setup._elevated_install_script()
        self.assertIn("Start-Process", script)
        self.assertIn("-Verb RunAs", script)
        self.assertIn("-EncodedCommand", script)

        marker = "'-EncodedCommand','"
        start = script.index(marker) + len(marker)
        encoded = script[start:script.index("'", start)]
        inner = base64.b64decode(encoded).decode("utf-16le")
        self.assertIn("Add-WindowsCapability -Online", inner)
        self.assertIn(setup.UK_TTS_CAPABILITY, inner)
        self.assertNotIn("Invoke-WebRequest", inner)
        self.assertNotIn("http://", inner)
        self.assertNotIn("https://", inner)

    def test_settings_uri_is_windows_speech(self):
        self.assertEqual(setup.SPEECH_SETTINGS_URI, "ms-settings:speech")


if __name__ == "__main__":
    unittest.main()
