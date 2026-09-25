"""v4.50 Light theme must cover raw Tk dashboard surfaces, not only ttk widgets."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "raphael" / "app.py"


class V450LightSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = APP.read_text(encoding="utf-8")
        cls.app = source[source.index("class RaphaelApp:"):]

    def test_main_gui_does_not_pin_old_dark_surface_backgrounds(self):
        for old in (
            'bg="#121820"',
            'bg="#171D26"',
            'bg="#0E131A"',
            'bg="#0C1016"',
            'bg="#080B10"',
            'bg="#11161E"',
        ):
            with self.subTest(old=old):
                self.assertNotIn(old, self.app)

    def test_dashboard_and_diagnostics_use_semantic_palette_fields(self):
        for required in (
            "bg=self.CARD",
            "bg=self.PANEL",
            "highlightbackground=self.BORDER",
            "fg=self.SUCCESS_TEXT",
            "fg=self.WARN_TEXT",
            "fg=self.DANGER_TEXT",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.app)


if __name__ == "__main__":
    unittest.main()
