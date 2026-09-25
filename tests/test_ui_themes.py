"""v4.50 neutral application appearance themes."""
import unittest

from raphael.ui_themes import UI_THEMES, normalize_ui_theme, resolve_ui_theme, ui_palette


class UIThemeTests(unittest.TestCase):
    def test_supported_modes_and_invalid_value(self):
        self.assertEqual(set(UI_THEMES), {"light", "dark", "system", "raphael"})
        for name in UI_THEMES:
            self.assertEqual(normalize_ui_theme(name), name)
        self.assertEqual(normalize_ui_theme("unknown"), "light")
        self.assertEqual(normalize_ui_theme(None), "light")

    def test_system_mode_resolves_without_changing_saved_choice(self):
        self.assertEqual(resolve_ui_theme("system", system_dark=True), "dark")
        self.assertEqual(resolve_ui_theme("system", system_dark=False), "light")
        self.assertEqual(resolve_ui_theme("raphael", system_dark=False), "raphael")

    def test_each_concrete_palette_has_complete_semantic_colors(self):
        required = {
            "bg", "panel", "card", "text", "muted", "accent", "accent_text",
            "footer", "border", "success_bg", "success_text", "warn_bg", "warn_text",
            "danger_bg", "danger_text",
        }
        for mode in ("light", "dark", "raphael"):
            palette = ui_palette(mode, system_dark=False)
            self.assertTrue(required.issubset(palette), mode)
        self.assertEqual(ui_palette("light")["bg"], "#FFFFFF")
        self.assertNotEqual(ui_palette("dark")["bg"], "#FFFFFF")
        self.assertEqual(ui_palette("raphael")["accent"], "#FFB14D")


if __name__ == "__main__":
    unittest.main()
