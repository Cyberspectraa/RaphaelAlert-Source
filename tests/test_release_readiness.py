"""Pre-release regressions: source-free portable privacy checks and consistent version."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'raphael'))
import app


class ReleaseVersionTests(unittest.TestCase):
    def test_application_and_build_defaults_match_current_version(self):
        version = app.VERSION
        self.assertRegex(version, r'^\d+\.\d+\.\d+$')
        build = (ROOT / 'scripts' / 'build-windows.ps1').read_text(encoding='utf-8')
        installer_build = (ROOT / 'scripts' / 'build-installer.ps1').read_text(encoding='utf-8')
        installer = (ROOT / 'packaging' / 'Raphael.iss').read_text(encoding='utf-8')
        self.assertIn(f"param([string]$Version = '{version}')", build)
        self.assertIn(f"param([string]$Version = '{version}')", installer_build)
        self.assertIn(f'#define MyAppVersion "{version}"', installer)


class PrivacyDiagnosticTests(unittest.TestCase):
    def check(self, directory, *, frozen):
        subject = SimpleNamespace(settings={})
        with patch.object(app, 'BASE', Path(directory)):
            with patch.object(app.sys, 'frozen', frozen, create=True):
                return app.RaphaelApp._diag_test_privacy_boundary(subject)

    def test_source_free_frozen_bundle_is_not_a_false_privacy_failure(self):
        # Real portable EXEs intentionally exclude both plaintext Python files.
        with tempfile.TemporaryDirectory() as path:
            status, detail = self.check(path, frozen=True)
        self.assertEqual(status, 'PASS', detail)
        self.assertIn('runtime', detail.lower())

    def test_frozen_runtime_rejects_retired_loaded_modules(self):
        with tempfile.TemporaryDirectory() as path:
            with patch.dict(sys.modules, {'discord.test_runtime': object()}):
                status, detail = self.check(path, frozen=True)
        self.assertEqual(status, 'FAIL', detail)

    def test_unfrozen_missing_source_is_still_a_failure(self):
        with tempfile.TemporaryDirectory() as path:
            status, detail = self.check(path, frozen=False)
        self.assertEqual(status, 'FAIL', detail)
        self.assertIn('audit', detail.lower())

    def test_unfrozen_source_audit_still_rejects_retired_runtime(self):
        with tempfile.TemporaryDirectory() as path:
            source = Path(path) / 'raphael'
            source.mkdir()
            (source / 'app.py').write_text('import sqlite3\n', encoding='utf-8')
            (source / 'always_on.py').write_text('# clean\n', encoding='utf-8')
            status, detail = self.check(path, frozen=False)
        self.assertEqual(status, 'FAIL', detail)
        self.assertIn('retired', detail.lower())

    def test_runtime_rejects_retired_bundled_artifact(self):
        with tempfile.TemporaryDirectory() as path:
            (Path(path) / 'anime_memory_seed.zip').write_bytes(b'test only')
            status, detail = self.check(path, frozen=True)
        self.assertEqual(status, 'FAIL', detail)

    def test_release_source_has_no_retired_viewer_or_discord_runtime(self):
        app_source = (ROOT / 'raphael' / 'app.py').read_text(encoding='utf-8').casefold()
        always_on = (ROOT / 'raphael' / 'always_on.py').read_text(encoding='utf-8').casefold()
        prohibited = ('class ' + 'viewer' + 'memory', 'import ' + 'sqlite3',
                      'self.' + 'memory', 'create table if not exists ' + 'viewers',
                      'create table if not exists ' + 'events')
        for token in prohibited:
            with self.subTest(token=token):
                self.assertNotIn(token, app_source)
        self.assertNotIn('discordbridge', always_on)
        self.assertNotIn('discord.py', always_on)


if __name__ == '__main__':
    unittest.main()
)
        build = (ROOT / 'scripts' / 'build-windows.ps1').read_text(encoding='utf-8')
        installer_build = (ROOT / 'scripts' / 'build-installer.ps1').read_text(encoding='utf-8')
        installer = (ROOT / 'packaging' / 'Raphael.iss').read_text(encoding='utf-8')
        self.assertIn(f"param([string]$Version = '{version}')", build)
        self.assertIn(f"param([string]$Version = '{version}')", installer_build)
        self.assertIn(f'#define MyAppVersion "{version}"', installer)


class PrivacyDiagnosticTests(unittest.TestCase):
    def check(self, directory, *, frozen):
        subject = SimpleNamespace(settings={})
        with patch.object(app, 'BASE', Path(directory)):
            with patch.object(app.sys, 'frozen', frozen, create=True):
                return app.RaphaelApp._diag_test_privacy_boundary(subject)

    def test_source_free_frozen_bundle_is_not_a_false_privacy_failure(self):
        # Real portable EXEs intentionally exclude both plaintext Python files.
        with tempfile.TemporaryDirectory() as path:
            status, detail = self.check(path, frozen=True)
        self.assertEqual(status, 'PASS', detail)
        self.assertIn('runtime', detail.lower())

    def test_frozen_runtime_rejects_retired_loaded_modules(self):
        with tempfile.TemporaryDirectory() as path:
            with patch.dict(sys.modules, {'discord.test_runtime': object()}):
                status, detail = self.check(path, frozen=True)
        self.assertEqual(status, 'FAIL', detail)

    def test_unfrozen_missing_source_is_still_a_failure(self):
        with tempfile.TemporaryDirectory() as path:
            status, detail = self.check(path, frozen=False)
        self.assertEqual(status, 'FAIL', detail)
        self.assertIn('audit', detail.lower())

    def test_unfrozen_source_audit_still_rejects_retired_runtime(self):
        with tempfile.TemporaryDirectory() as path:
            source = Path(path) / 'raphael'
            source.mkdir()
            (source / 'app.py').write_text('import sqlite3\n', encoding='utf-8')
            (source / 'always_on.py').write_text('# clean\n', encoding='utf-8')
            status, detail = self.check(path, frozen=False)
        self.assertEqual(status, 'FAIL', detail)
        self.assertIn('retired', detail.lower())

    def test_runtime_rejects_retired_bundled_artifact(self):
        with tempfile.TemporaryDirectory() as path:
            (Path(path) / 'anime_memory_seed.zip').write_bytes(b'test only')
            status, detail = self.check(path, frozen=True)
        self.assertEqual(status, 'FAIL', detail)

    def test_release_source_has_no_retired_viewer_or_discord_runtime(self):
        app_source = (ROOT / 'raphael' / 'app.py').read_text(encoding='utf-8').casefold()
        always_on = (ROOT / 'raphael' / 'always_on.py').read_text(encoding='utf-8').casefold()
        prohibited = ('class ' + 'viewer' + 'memory', 'import ' + 'sqlite3',
                      'self.' + 'memory', 'create table if not exists ' + 'viewers',
                      'create table if not exists ' + 'events')
        for token in prohibited:
            with self.subTest(token=token):
                self.assertNotIn(token, app_source)
        self.assertNotIn('discordbridge', always_on)
        self.assertNotIn('discord.py', always_on)


if __name__ == '__main__':
    unittest.main()
