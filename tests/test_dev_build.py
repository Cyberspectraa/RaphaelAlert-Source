import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class DevBuildContractTests(unittest.TestCase):
    def test_dev_identity_and_isolated_storage(self):
        app = (ROOT / "raphael" / "app.py").read_text(encoding="utf-8")
        runtime = (ROOT / "raphael" / "runtime_paths.py").read_text(encoding="utf-8")
        cache = (ROOT / "raphael" / "custom_voice_pack.py").read_text(encoding="utf-8")
        self.assertIn('DEV_BUILD = True', app)
        self.assertIn('APP_NAME = "Raphael TTS Dev"', app)
        self.assertIn('VERSION = "4.52.0-dev.1"', app)
        self.assertIn('RaphaelTTSDev', runtime)
        self.assertIn('RaphaelTTSDev', cache)

    def test_dev_is_raphael_only_and_custom_voice_on(self):
        app = (ROOT / "raphael" / "app.py").read_text(encoding="utf-8")
        cfg = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["assistant_persona"], "raphael")
        self.assertTrue(cfg["custom_voice_enabled"])
        self.assertIn('values=(("Raphael",) if DEV_BUILD else persona_choices())', app)
        self.assertIn('updated["assistant_persona"] = "raphael" if DEV_BUILD', app)
        self.assertIn('updated["custom_voice_enabled"] = True if DEV_BUILD', app)

    def test_dev_package_name_is_distinct(self):
        spec = (ROOT / "packaging" / "RaphaelDev.spec").read_text(encoding="utf-8")
        self.assertEqual(spec.count("name='RaphaelDev'"), 2)
        self.assertNotIn("name='Raphael'", spec)

if __name__ == "__main__":
    unittest.main()
