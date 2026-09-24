"""The public installer must not carry Raphael's private plaintext source files."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PublicBundleHygieneTests(unittest.TestCase):
    def test_pyinstaller_spec_does_not_add_private_source_as_data(self):
        spec = (ROOT / 'packaging' / 'Raphael.spec').read_text(encoding='utf-8')
        self.assertNotIn("(str(app_root/'raphael'/'app.py'),'raphael')", spec)
        self.assertNotIn("(str(app_root/'raphael'/'always_on.py'),'raphael')", spec)
        self.assertNotIn("(str(app_root/'requirements.txt'),'.')", spec)
        self.assertIn("(str(app_root/'assets'),'assets')", spec)
        self.assertIn("(str(app_root/'config'),'config')", spec)

    def test_windows_build_fails_if_plaintext_private_source_is_in_distribution(self):
        build = (ROOT / 'scripts' / 'build-windows.ps1').read_text(encoding='utf-8')
        self.assertIn('dist/Raphael', build)
        self.assertIn('Get-ChildItem -Path $bundle -Recurse -File', build)
        # The build uses extension comparison, not wildcard path patterns.
        self.assertIn("'.py'", build)
        self.assertIn("'.pyw'", build)
        self.assertIn("requirements.txt", build)
        self.assertIn("if ($readableSource.Count -gt 0)", build)
        self.assertIn("throw 'Distribution includes plaintext application source or requirements; refusing build'", build)
        self.assertLess(build.index('PyInstaller --noconfirm'), build.index('Get-ChildItem -Path $bundle -Recurse -File'))


if __name__ == '__main__':
    unittest.main()
