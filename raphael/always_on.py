from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

from runtime_paths import resource_root


try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None
    Image = None
    ImageDraw = None


# These names are retained only so v4.51 can remove registrations created by
# older Raphael builds. New builds never create, repair, or enable Auto Start.
_RETIRED_STARTUP_TASK_NAME = "RaphaelAI Background"
_RETIRED_STARTUP_RUN_VALUE = "RaphaelAI"
_RETIRED_STARTUP_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RETIRED_STARTUP_LAUNCHER = "RaphaelAI-Background.vbs"


def tray_library_available():
    return pystray is not None and Image is not None and ImageDraw is not None


def _local_data_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local).expanduser() / "RaphaelTTS"
    user = os.environ.get("USERPROFILE")
    if user:
        return Path(user).expanduser() / "AppData" / "Local" / "RaphaelTTS"
    return Path.home() / "AppData" / "Local" / "RaphaelTTS"


def retire_windows_autostart(log=None) -> dict:
    """Remove Raphael Auto Start registrations left by older builds.

    v4.51 deliberately has no code path that can enable Auto Start again. This
    cleanup is idempotent and targets only Raphael's historical registry value,
    Task Scheduler task, and VBS launcher.
    """
    result = {
        "registry_removed": False,
        "legacy_task_removed": False,
        "legacy_launcher_removed": False,
    }
    if os.name != "nt":
        return result

    try:
        import winreg
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                _RETIRED_STARTUP_RUN_KEY,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.DeleteValue(key, _RETIRED_STARTUP_RUN_VALUE)
            result["registry_removed"] = True
        except FileNotFoundError:
            pass
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (2,):
                raise
    except Exception as exc:
        if log:
            log.warning(f"Retired Auto Start registry cleanup warning | error={exc!r}", gui=False)

    try:
        task = subprocess.run(
            ["schtasks.exe", "/Delete", "/TN", _RETIRED_STARTUP_TASK_NAME, "/F"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        result["legacy_task_removed"] = task.returncode == 0
    except Exception as exc:
        if log:
            log.warning(f"Retired Auto Start task cleanup warning | error={exc!r}", gui=False)

    try:
        launcher = _local_data_dir() / _RETIRED_STARTUP_LAUNCHER
        if launcher.is_file():
            launcher.unlink()
            result["legacy_launcher_removed"] = True
    except Exception as exc:
        if log:
            log.warning(f"Retired Auto Start launcher cleanup warning | error={exc!r}", gui=False)

    if log and any(result.values()):
        log.info(
            "Retired Windows Auto Start removed | "
            f"registry_removed={result['registry_removed']} | "
            f"legacy_task_removed={result['legacy_task_removed']} | "
            f"legacy_launcher_removed={result['legacy_launcher_removed']}",
            gui=False,
        )
    return result


class TrayController:
    """Windows notification-area controller.

    Manual launches can stay visible; --background launches withdraw the Tk
    window and live entirely in the tray.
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
