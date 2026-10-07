import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

import always_on


class _Key:
    def __enter__(self):
        return object()

    def __exit__(self, *_args):
        return False


class RetiredAutoStartTests(unittest.TestCase):
    def test_non_windows_cleanup_is_a_noop(self):
        with patch.object(always_on.os, "name", "posix"):
            result = always_on.retire_windows_autostart()
        self.assertEqual(
            result,
            {
                "registry_removed": False,
                "legacy_task_removed": False,
                "legacy_launcher_removed": False,
            },
        )

    def test_windows_cleanup_removes_only_legacy_raphael_registration(self):
        with tempfile.TemporaryDirectory() as temp:
            launcher = Path(temp) / "RaphaelTTS" / "RaphaelAI-Background.vbs"
            launcher.parent.mkdir(parents=True)
            launcher.write_text("legacy", encoding="utf-8")

            delete_value = MagicMock()
            fake_winreg = SimpleNamespace(
                HKEY_CURRENT_USER=1,
                KEY_SET_VALUE=2,
                OpenKey=MagicMock(return_value=_Key()),
                DeleteValue=delete_value,
            )
            env = dict(os.environ)
            env["LOCALAPPDATA"] = temp

            with (
                patch.object(always_on.os, "name", "nt"),
                patch.object(always_on.os, "environ", env),
                patch.dict(sys.modules, {"winreg": fake_winreg}),
                patch(
                    "always_on.subprocess.run",
                    return_value=SimpleNamespace(returncode=0),
                ) as run_task,
            ):
                result = always_on.retire_windows_autostart()

            self.assertTrue(result["registry_removed"])
            self.assertTrue(result["legacy_task_removed"])
            self.assertTrue(result["legacy_launcher_removed"])
            self.assertFalse(launcher.exists())
            delete_value.assert_called_once_with(unittest.mock.ANY, "RaphaelAI")
            args = run_task.call_args.args[0]
            self.assertEqual(
                args,
                ["schtasks.exe", "/Delete", "/TN", "RaphaelAI Background", "/F"],
            )


if __name__ == "__main__":
    unittest.main()
