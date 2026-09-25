from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from runtime_paths import resource_root


try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None
    Image = None
    ImageDraw = None

STARTUP_TASK_NAME = "RaphaelAI Background"  # legacy Task Scheduler name
STARTUP_RUN_VALUE = "RaphaelAI"
STARTUP_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _safe(value, limit=500):
    text = " ".join(str(value or "").replace("\x00", "").split())
    return text[:limit]








def tray_library_available():
    return pystray is not None and Image is not None and ImageDraw is not None










class WindowsStartupManager:
    """Per-user Windows startup registration for Raphael's hidden tray runtime.

    The primary mechanism is HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.
    v4.32+ launches pythonw + Raphael directly and passes --startup-delay to app.py,
    avoiding the fragile LocalAppData VBS shim used by v4.31.x. Existing VBS/old
    Task Scheduler registrations are migration-only and are repaired/removed when
    Raphael is next launched manually.
    """

    def __init__(self, base_dir: Path, log=None):
        self.base_dir = Path(base_dir)
        self.log = log
        self._enabled_cache = None
        self._enabled_cache_at = 0.0
        self._mechanism_cache = "DISABLED"

    def _pythonw(self):
        venv = self.base_dir / ".venv" / "Scripts" / "pythonw.exe"
        if venv.is_file():
            return venv
        current = Path(sys.executable)
        if os.name == "nt" and current.name.lower() == "python.exe":
            sibling = current.with_name("pythonw.exe")
            if sibling.is_file():
                return sibling
        return current

    def _local_data_dir(self):
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local).expanduser() / "RaphaelTTS"
        user = os.environ.get("USERPROFILE")
        if user:
            return Path(user).expanduser() / "AppData" / "Local" / "RaphaelTTS"
        return Path.home() / "AppData" / "Local" / "RaphaelTTS"

    def _launcher_path(self):
        return self._local_data_dir() / "RaphaelAI-Background.vbs"

    def command_line(self, delay_seconds=0):
        """Return the direct hidden startup command.

        v4.31.x used a LocalAppData VBS shim.  If that shim disappeared, Windows
        Script Host showed an error before Raphael could repair itself.  Launch
        pythonw directly from HKCU Run instead; app.py already supports a bounded
        --startup-delay, so no fragile sidecar script is required.
        """
        delay_seconds = max(0, min(120, int(delay_seconds or 0)))
        # Prefer the native no-console launcher when this is an EXE release.
        # Older source-only installations retain their existing pythonw path.
        exe = self.base_dir / "Raphael.exe"
        if exe.is_file():
            command = f'"{exe}"'
        else:
            pythonw = self._pythonw()
            app = self.base_dir / "raphael" / "app.py"
            command = f'"{pythonw}" "{app}" --background'
        if delay_seconds:
            command += f" --startup-delay {delay_seconds}"
        return command

    def startup_entry_command(self, delay_seconds=15):
        return self.command_line(delay_seconds=delay_seconds)

    @staticmethod
    def _vbs_string(value):
        return str(value).replace('"', '""')

    def _write_launcher(self, delay_seconds=15):
        delay_seconds = max(0, min(120, int(delay_seconds or 0)))
        launcher = self._launcher_path()
        launcher.parent.mkdir(parents=True, exist_ok=True)
        command = self.command_line()
        # WScript is GUI-only, so there is no console flash. The wait happens before
        # Raphael starts, leaving Windows login responsive on slower machines.
        text = (
            'Option Explicit\r\n'
            'Dim shell\r\n'
            'Set shell = CreateObject("WScript.Shell")\r\n'
            f'WScript.Sleep {delay_seconds * 1000}\r\n'
            f'shell.Run "{self._vbs_string(command)}", 0, False\r\n'
        )
        launcher.write_text(text, encoding="utf-16")
        if not launcher.is_file() or launcher.stat().st_size < 40:
            raise RuntimeError("Raphael background startup launcher could not be created")
        return launcher

    def _read_run_value(self):
        if os.name != "nt":
            return ""
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_RUN_KEY, 0, winreg.KEY_READ) as key:
                value, _kind = winreg.QueryValueEx(key, STARTUP_RUN_VALUE)
                return str(value or "").strip()
        except (FileNotFoundError, OSError):
            return ""

    def _write_run_value(self, command):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, STARTUP_RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as key:
            winreg.SetValueEx(key, STARTUP_RUN_VALUE, 0, winreg.REG_SZ, str(command))
            saved, _kind = winreg.QueryValueEx(key, STARTUP_RUN_VALUE)
        if str(saved or "").strip() != str(command).strip():
            raise RuntimeError("Windows Run startup entry did not verify after writing")

    def _delete_run_value(self):
        if os.name != "nt":
            return False
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, STARTUP_RUN_VALUE)
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            if getattr(exc, "winerror", None) in (2,):
                return False
            raise

    def _legacy_task_exists(self):
        if os.name != "nt":
            return False
        try:
            result = subprocess.run(
                ["schtasks.exe", "/Query", "/TN", STARTUP_TASK_NAME],
                capture_output=True, text=True, timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.returncode == 0
        except Exception:
            return False

    def _remove_legacy_task(self):
        if os.name != "nt":
            return False
        try:
            result = subprocess.run(
                ["schtasks.exe", "/Delete", "/TN", STARTUP_TASK_NAME, "/F"],
                capture_output=True, text=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.returncode == 0
        except Exception:
            return False

    def status(self, force=False, max_age=60.0):
        if os.name != "nt":
            return {"enabled": False, "mechanism": "UNSUPPORTED", "command": "", "launcher": "", "legacy_task": False}
        now = time.monotonic()
        if (
            not force and self._enabled_cache is not None and
            (now - self._enabled_cache_at) < max(1.0, float(max_age))
        ):
            return {
                "enabled": bool(self._enabled_cache),
                "mechanism": self._mechanism_cache,
                "command": self._read_run_value(),
                "launcher": str(self._launcher_path()),
                "legacy_task": self._legacy_task_exists(),
            }
        command = self._read_run_value()
        expected = self.startup_entry_command(delay_seconds=15)
        installed_exe = (self.base_dir / "Raphael.exe").is_file()
        pythonw_ok = installed_exe or Path(self._pythonw()).is_file()
        app_ok = installed_exe or (self.base_dir / "raphael" / "app.py").is_file()
        legacy = self._legacy_task_exists()
        if command == expected and pythonw_ok and app_ok:
            enabled = True
            mechanism = "REGISTRY RUN"
        elif command and command.casefold().startswith("wscript") and self._launcher_path().is_file():
            # Kept only so an older installation can be recognized long enough to
            # migrate itself on the next manual launch.
            enabled = True
            mechanism = "REGISTRY RUN (LEGACY SHIM)"
        elif legacy:
            enabled = True
            mechanism = "TASK SCHEDULER (LEGACY)"
        elif command:
            enabled = False
            mechanism = "REGISTRY RUN (BROKEN/STALE)"
        else:
            enabled = False
            mechanism = "DISABLED"
        self._enabled_cache = enabled
        self._enabled_cache_at = now
        self._mechanism_cache = mechanism
        return {
            "enabled": enabled,
            "mechanism": mechanism,
            "command": command,
            "launcher": str(self._launcher_path()),
            "legacy_task": legacy,
        }

    def is_enabled(self, force=False, max_age=60.0):
        return bool(self.status(force=force, max_age=max_age).get("enabled"))

    def mechanism(self, force=False):
        return str(self.status(force=force).get("mechanism") or "DISABLED")

    def enable(self, delay_seconds=15):
        if os.name != "nt":
            raise RuntimeError("Windows auto-start can only be configured on Windows")
        installed_exe = (self.base_dir / "Raphael.exe").is_file()
        pythonw = Path(self._pythonw())
        app = self.base_dir / "raphael" / "app.py"
        if not installed_exe and not pythonw.is_file():
            raise RuntimeError(f"Raphael Python environment was not found: {pythonw}")
        if not installed_exe and not app.is_file():
            raise RuntimeError(f"Raphael app.py was not found: {app}")
        command = self.startup_entry_command(delay_seconds=delay_seconds)
        self._write_run_value(command)
        legacy_removed = self._remove_legacy_task()
        # Remove the v4.31.x shim after the direct registry entry is safely written.
        stale_launcher_removed = False
        try:
            launcher = self._launcher_path()
            if launcher.exists():
                launcher.unlink()
                stale_launcher_removed = True
        except Exception:
            pass
        verify = self._read_run_value()
        if verify != command:
            raise RuntimeError("Windows auto-start entry could not be verified")
        self._enabled_cache = True
        self._enabled_cache_at = time.monotonic()
        self._mechanism_cache = "REGISTRY RUN"
        if self.log:
            self.log.info(
                f"Windows startup enabled | mechanism='HKCU Run direct launcher' | value={STARTUP_RUN_VALUE!r} | "
                f"command={command!r} | delay_seconds={int(delay_seconds)} | legacy_task_removed={legacy_removed} | "
                f"stale_vbs_removed={stale_launcher_removed}",
                gui=False,
            )
        return True

    def repair_if_needed(self, delay_seconds=15):
        """Self-heal an existing enabled/stale startup registration.

        This intentionally does nothing for users who have no Run value and no
        legacy task.  If Raphael had previously been enabled, a manual launch of a
        newer build rewrites the entry to the current folder and removes the old
        VBS dependency, so future Windows logins work again.
        """
        if os.name != "nt":
            return False
        command = self._read_run_value()
        legacy = self._legacy_task_exists()
        if not command and not legacy:
            return False
        expected = self.startup_entry_command(delay_seconds=delay_seconds)
        if command == expected and ((self.base_dir / "Raphael.exe").is_file() or (Path(self._pythonw()).is_file() and (self.base_dir / "raphael" / "app.py").is_file())):
            return False
        try:
            self.enable(delay_seconds=delay_seconds)
            if self.log:
                self.log.info("Windows startup self-repair complete", gui=False)
            return True
        except Exception as exc:
            if self.log:
                self.log.warning(f"Windows startup self-repair failed | error={exc!r}", gui=False)
            return False

    def disable(self):
        if os.name != "nt":
            return False
        removed_run = self._delete_run_value()
        removed_task = self._remove_legacy_task()
        removed_launcher = False
        try:
            launcher = self._launcher_path()
            if launcher.exists():
                launcher.unlink()
                removed_launcher = True
        except Exception:
            pass
        self._enabled_cache = False
        self._enabled_cache_at = time.monotonic()
        self._mechanism_cache = "DISABLED"
        if self.log:
            self.log.info(
                f"Windows startup disabled | registry_removed={removed_run} | legacy_task_removed={removed_task} | launcher_removed={removed_launcher}",
                gui=False,
            )
        return bool(removed_run or removed_task or removed_launcher)



class TrayController:
    """Windows notification-area controller. Manual launches can stay visible;
    --background launches withdraw the Tk window and live entirely in the tray.
    """

    def __init__(self, app, log):
        self.app = app
        self.log = log
        self.icon = None
        self.thread = None

    def available(self):
        return os.name == "nt" and tray_library_available()

    def _image(self):
        # Use the same official asset as the EXE/window so the app has one
        # consistent identity everywhere. Keep the old procedural circles only
        # as a safe fallback for source checkouts that have not generated assets.
        try:
            icon_path = resource_root() / "assets" / "raphael_icon.png"
            if icon_path.is_file():
                with Image.open(icon_path) as source:
                    return source.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
        except Exception:
            pass
        image = Image.new("RGBA", (64, 64), (10, 14, 20, 255))
        draw = ImageDraw.Draw(image)
        draw.ellipse((6, 6, 58, 58), outline=(255, 177, 77, 255), width=4)
        draw.ellipse((17, 17, 47, 47), outline=(90, 204, 255, 255), width=3)
        draw.ellipse((26, 26, 38, 38), fill=(255, 140, 48, 255))
        return image

    def _tk(self, fn):
        try:
            self.app.root.after(0, fn)
        except Exception:
            pass

    def start(self):
        if not self.available():
            return False
        if self.thread and self.thread.is_alive():
            return True
        menu = pystray.Menu(
            pystray.MenuItem("Open Raphael", lambda *_: self._tk(self.app.show_window), default=True),
            pystray.MenuItem("Prepare Stream", lambda *_: self._tk(self.app.prepare_stream)),
            pystray.MenuItem("Reconnect TikFinity", lambda *_: self._tk(self.app.connect)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Emergency Reset", lambda *_: self._tk(self.app.emergency_reset)),
            pystray.MenuItem("Exit Raphael", lambda *_: self._tk(self.app.quit_app)),
        )
        self.icon = pystray.Icon("RaphaelAI", self._image(), "RaphaelAI", menu)
        self.thread = threading.Thread(target=self.icon.run, daemon=True, name="Raphael-SystemTray")
        self.thread.start()
        self.log.info("System tray started | backend=pystray", gui=False)
        return True

    def stop(self):
        try:
            if self.icon is not None:
                self.icon.stop()
        except Exception:
            pass
        self.icon = None
