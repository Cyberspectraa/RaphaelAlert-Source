"""Update controls must not prompt for an additional download approval or install silently."""
import inspect
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'raphael'))
from update_client import Release
from update_flow import UpdateFlow
import launcher

class FakeButton:
    def __init__(self): self.properties = {}
    def configure(self, **kw): self.properties.update(kw)
    def pack(self, **kw): self.properties['visible'] = True
    def pack_forget(self): self.properties['visible'] = False

class UpdaterEntrypointTests(unittest.TestCase):
    def test_entrypoint_keeps_background_launcher(self):
        spec = (ROOT / 'packaging' / 'Raphael.spec').read_text(encoding='utf-8')
        self.assertIn('app.RaphaelApp = UpdatableRaphaelApp', inspect.getsource(launcher.main))
        self.assertIn("'launcher.py'", spec)
        self.assertIn('console=False', spec)

    def test_newer_release_downloads_without_second_confirmation(self):
        app = launcher.UpdatableRaphaelApp.__new__(launcher.UpdatableRaphaelApp)
        app.root = None
        app._update_button, app._install_button = FakeButton(), FakeButton()
        app._update_flow = UpdateFlow()
        app._update_flow.begin()
        app._on_ui = lambda fn: fn()
        app._update_ready = lambda: None
        app._update_failure = lambda error: self.fail(error)
        release = Release('4.49.1', 'Raphael-Setup-4.49.1.exe', 'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.49.1/Raphael-Setup-4.49.1.exe', 3, '0'*64)
        with patch('launcher.download_verified', return_value=Path('verified.exe')) as download, \
             patch('launcher.verify_cached', return_value=True), \
             patch('launcher.user_data_root', return_value=Path('somewhere')), \
             patch('launcher.threading.Thread') as thread, \
             patch('launcher.messagebox.askyesno', side_effect=AssertionError('no extra download approval')), \
             patch('launcher.messagebox.showinfo'):
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs['target']()
            app._show_release(release)
        download.assert_called_once()
        self.assertTrue(app._update_flow.can_install)
        self.assertTrue(app._install_button.properties['visible'])

    def test_install_requires_confirmation_and_does_not_force_exit(self):
        app = launcher.UpdatableRaphaelApp.__new__(launcher.UpdatableRaphaelApp)
        app.root = None
        app._update_button, app._install_button = FakeButton(), FakeButton()
        app._update_flow = UpdateFlow()
        app._update_flow.begin(); app._update_flow.start_download()
        release = Release('4.49.1', 'Raphael-Setup-4.49.1.exe', 'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.49.1/Raphael-Setup-4.49.1.exe', 3, '0'*64)
        app._update_flow.set_ready(release, Path('verified.exe'))
        with patch('launcher.messagebox.askyesno', return_value=False), patch('launcher.launch_installer') as launch:
            app.install_update()
        launch.assert_not_called()
        self.assertFalse(getattr(app, '_force_exit', False))

if __name__ == '__main__': unittest.main()
