import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from always_on import WindowsStartupManager

class ExeStartupTests(unittest.TestCase):
    def test_exe_is_preferred_when_present(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base/'Raphael.exe').write_bytes(b'MZ')
            manager = WindowsStartupManager(base)
            self.assertEqual(manager.command_line(), f'"{base / "Raphael.exe"}"')
            self.assertEqual(manager.startup_entry_command(15), f'"{base / "Raphael.exe"}" --startup-delay 15')

    def test_pythonw_remains_fallback_for_source_installs(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            executable=base / ".venv" / "Scripts" / "pythonw.exe"
            executable.parent.mkdir(parents=True)
            executable.write_bytes(b"MZ")
            manager=WindowsStartupManager(base)
            command=manager.command_line()
            self.assertIn('pythonw.exe',command)
            self.assertIn('--background',command)

if __name__=='__main__': unittest.main()
