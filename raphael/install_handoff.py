"""Explicit, verified handoff to the normal Windows installer.

The installer itself owns the running-app guard. Raphael never kills itself,
updates its running files, or bypasses Windows Security.
"""
from __future__ import annotations
from pathlib import Path
import subprocess
import sys
from update_client import Release, UpdateRejected
from update_service import verify_cached


def _is_windows() -> bool:
    return sys.platform == 'win32'


def prepare_install(release: Release, path: Path, updates_dir: Path,
                    is_stream_active: bool | None,
                    user_confirmed_unknown: bool = False) -> Path:
    """Return the exact, verified cached installer or reject the handoff."""
    if is_stream_active is True:
        raise UpdateRejected('Finish the livestream before installing an update')
    if is_stream_active is None and not user_confirmed_unknown:
        raise UpdateRejected('Confirm you have finished streaming before installing')
    if not verify_cached(release, path, updates_dir):
        raise UpdateRejected('The downloaded installer has changed or is incomplete. Check for updates again')
    return Path(path).absolute()


def launch_installer(release: Release, path: Path, updates_dir: Path,
                     is_stream_active: bool | None,
                     user_confirmed_unknown: bool = False) -> None:
    """Rehash just before launch; Inno Setup asks the user to exit Raphael."""
    if not _is_windows():
        raise UpdateRejected('The Raphael installer runs on Windows only')
    validated = prepare_install(release, path, updates_dir, is_stream_active,
                                user_confirmed_unknown=user_confirmed_unknown)
    try:
        subprocess.Popen([str(validated)], shell=False, close_fds=True)
    except OSError as exc:
        raise UpdateRejected('Windows could not start the verified installer') from exc
