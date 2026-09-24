"""Entry point retains the engine but changes only the opt-in update flow."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class UpdaterEntrypointTests(unittest.TestCase):
    def test_entrypoint_composes_existing_app_without_polling(self):
        launcher = (ROOT / 'raphael' / 'launcher.py').read_text(encoding='utf-8')
        spec = (ROOT / 'packaging' / 'Raphael.spec').read_text(encoding='utf-8')
        self.assertIn('class UpdatableRaphaelApp(app.RaphaelApp)', launcher)
        self.assertIn('app.RaphaelApp = UpdatableRaphaelApp', launcher)
        self.assertIn("'launcher.py'", spec)
        self.assertIn('console=False', spec)
        self.assertIn('download_verified(', launcher)
        self.assertIn('Install update', launcher)
        self.assertIn('def install_update(', launcher)
        self.assertIn('launch_installer(', launcher)
        self.assertNotIn('Open the downloaded installer folder now', launcher)
        self.assertNotIn('Download {release.name}', launcher)
        self.assertNotIn('subprocess.Popen', launcher)
        self.assertNotIn('root.after(60000', launcher)

if __name__ == '__main__': unittest.main()
