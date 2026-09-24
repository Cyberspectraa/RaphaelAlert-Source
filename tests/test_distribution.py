import os
from types import SimpleNamespace
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'raphael'))

class DistributionTests(unittest.TestCase):
    def test_runtime_paths_unfrozen_and_frozen(self):
        from runtime_paths import resource_root, user_data_root
        with patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(resource_root(), ROOT)
        with tempfile.TemporaryDirectory() as d:
            with patch.object(sys,'frozen',True,create=True),patch.object(sys,'_MEIPASS',d,create=True):
                self.assertEqual(resource_root(),Path(d).resolve())
                self.assertNotEqual(user_data_root(),Path(d))

    def test_frozen_resource_root_resolves_aliases(self):
        from runtime_paths import resource_root
        with tempfile.TemporaryDirectory() as d:
            alias = Path(d) / '..' / Path(d).name
            with patch.object(sys, 'frozen', True, create=True), patch.object(sys, '_MEIPASS', str(alias), create=True):
                self.assertEqual(resource_root(), alias.resolve())

    def test_installed_autostart_does_not_require_python(self):
        from always_on import WindowsStartupManager
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            (base/'Raphael.exe').write_bytes(b'MZ')
            m=WindowsStartupManager(base)
            with patch('always_on.os',SimpleNamespace(name='nt',environ=os.environ)), patch.object(m,'_read_run_value',return_value=m.startup_entry_command(15)),patch.object(m,'_legacy_task_exists',return_value=False):
                self.assertTrue(m.status(force=True)['enabled'])
            with patch('always_on.os',SimpleNamespace(name='nt',environ=os.environ)),patch.object(m,'_write_run_value') as write,patch.object(m,'_read_run_value',return_value=m.startup_entry_command(15)),patch.object(m,'_remove_legacy_task',return_value=False):
                self.assertTrue(m.enable(15))
                write.assert_called_once()
            with patch('always_on.os',SimpleNamespace(name='nt',environ=os.environ)),patch.object(m,'_read_run_value',return_value=''),patch.object(m,'_legacy_task_exists',return_value=False):
                self.assertFalse(m.repair_if_needed())

    def test_source_audit_rejects_binaries_state_and_secrets(self):
        from tools.audit_source import check_tree
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'raphael').mkdir(); (p/'raphael'/'app.py').write_text('print("ok")')
            self.assertEqual(check_tree(p),[])
            (p/'.venv').mkdir(); (p/'logs').mkdir(); (p/'logs'/'raphael.log').write_text('abc')
            (p/'config').mkdir(); (p/'config'/'settings.json').write_text('{"api_'+'key": "do-not-upload"}')
            problems=' '.join(check_tree(p))
            self.assertIn('.venv',problems);self.assertIn('logs',problems);self.assertIn('api_key',problems)

    def test_inno_contract_and_spec(self):
        iss=(ROOT/'packaging'/'Raphael.iss').read_text()
        self.assertIn('PrivilegesRequired=lowest',iss)
        self.assertIn('DefaultDirName={localappdata}\\Programs\\Raphael',iss)
        self.assertIn('Uninstallable=yes',iss)
        self.assertIn('Raphael.exe',iss)
        self.assertNotIn('RaphaelTTS}',iss)
        self.assertNotIn('runatstartup',iss.lower())
        self.assertIn('AppMutex=Local\\RaphaelTTS_SingleInstance_v1', iss)
        self.assertTrue((ROOT/'scripts'/'build-installer.ps1').is_file())
        spec=(ROOT/'packaging'/'Raphael.spec').read_text()
        self.assertIn('console=False',spec)
        self.assertIn('COLLECT(',spec)
        self.assertIn('root=Path(SPECPATH).resolve()',spec)
        self.assertNotIn('onefile',spec.lower())
        self.assertNotIn('.venv',spec)

if __name__=='__main__':unittest.main()
