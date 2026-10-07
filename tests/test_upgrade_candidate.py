"""Installer upgrade safety contract."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UpgradeCandidateTests(unittest.TestCase):
    def test_installer_keeps_user_data_and_rejects_running_instance(self):
        installer = (ROOT / 'packaging' / 'Raphael.iss').read_text(encoding='utf-8')
        for required in (
            'AppId={{675E8C07-34EF-4B16-9EC9-7D9B6B29C420}',
            r'DefaultDirName={localappdata}\Programs\Raphael',
            r'AppMutex=Local\RaphaelTTS_SingleInstance_v1',
            'CloseApplications=no', 'RestartApplications=no',
            'UsePreviousAppDir=yes',
        ):
            with self.subTest(required=required):
                self.assertIn(required, installer)
        self.assertNotIn('RaphaelTTS\\settings.json', installer)



if __name__ == '__main__':
    unittest.main()
