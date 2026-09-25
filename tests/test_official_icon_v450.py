"""v4.50 official icon contract.

The icon is intentionally generated from deterministic geometry rather than an
image-generation model. Tests protect the one-brand-asset wiring across the
Windows executable, installer, Tk windows and system tray.
"""
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class OfficialIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.generator = (ROOT / "tools" / "generate_icon_assets.py").read_text(encoding="utf-8")
        cls.build = (ROOT / "scripts" / "build-windows.ps1").read_text(encoding="utf-8")
        cls.spec = (ROOT / "packaging" / "Raphael.spec").read_text(encoding="utf-8")
        cls.installer = (ROOT / "packaging" / "Raphael.iss").read_text(encoding="utf-8")
        cls.app = (ROOT / "raphael" / "app.py").read_text(encoding="utf-8")
        cls.tray = (ROOT / "raphael" / "always_on.py").read_text(encoding="utf-8")

    def test_icon_is_deterministic_procedural_art(self):
        self.assertIn("hand-authored Pillow drawing primitives", self.generator)
        self.assertIn("ImageDraw", self.generator)
        self.assertIn("raphael_icon.png", self.generator)
        self.assertIn("raphael.ico", self.generator)
        self.assertNotIn("requests.", self.generator)
        self.assertNotIn("http://", self.generator)
        self.assertNotIn("https://", self.generator)

    def test_windows_build_generates_icon_before_pyinstaller(self):
        generate_at = self.build.index("tools/generate_icon_assets.py")
        pyinstaller_at = self.build.index("PyInstaller")
        self.assertLess(generate_at, pyinstaller_at)
        self.assertIn("assets\\raphael_icon.png", self.build)
        self.assertIn("assets\\raphael.ico", self.build)

    def test_exe_and_installer_use_official_icon(self):
        self.assertIn("icon=str(app_root/'assets'/'raphael.ico')", self.spec)
        self.assertIn("SetupIconFile=..\\assets\\raphael.ico", self.installer)
        self.assertIn("UninstallDisplayIcon={app}\\Raphael.exe", self.installer)

    def test_windows_and_tray_share_same_runtime_png(self):
        self.assertIn('APP_ICON_PATH = BASE / "assets" / "raphael_icon.png"', self.app)
        self.assertIn('APP_ICON_ICO_PATH = BASE / "assets" / "raphael.ico"', self.app)
        self.assertIn("window.iconbitmap(str(APP_ICON_ICO_PATH))", self.app)
        self.assertIn("window.after_idle(apply_windows_ico)", self.app)
        self.assertIn("apply_window_icon(self.root)", self.app)
        self.assertIn("apply_window_icon(self.window)", self.app)
        self.assertIn('resource_root() / "assets" / "raphael_icon.png"', self.tray)

    def test_disabled_secondary_buttons_stay_inside_app_palette(self):
        self.assertIn('"Secondary.TButton", font=', self.app)
        self.assertIn('background=[("disabled", control)', self.app)
        self.assertIn('foreground=[("disabled", self.MUTED)', self.app)
        self.assertIn('lightcolor=[("disabled", control)', self.app)
        self.assertIn('darkcolor=[("disabled", control)', self.app)


if __name__ == "__main__":
    unittest.main()
