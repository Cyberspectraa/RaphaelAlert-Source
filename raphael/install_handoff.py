"""No generic installer commands: only a freshly reverified release asset can run."""
from __future__ import annotations
import os
from pathlib import Path
import subprocess
from update_client import Release, UpdateRejected
from update_service import verify_cached


def prepare_install(release: Release, path: Path, updates_dir: Path) -> Path:
    """Require canonical per-user updates path and rehash on every install request."""
    path, updates_dir = Path(path), Path(updates_dir)
    expected = updates_dir.resolve() / release.name
    if path.is_symlink() or updates_dir.is_symlink() or path.resolve() != expected:
        raise UpdateRejected('Unexpected installer file location')
    if not verify_cached(release, path, updates_dir):
        raise UpdateRejected('Downloaded installer changed; check for updates again')
    return expected


def launch_installer(path: Path) -> None:
    """Start the validated Windows installer; Inno Setup will ask Raphael to exit."""
    if os.name != 'nt':
        raise UpdateRejected('Installer handoff is supported only on Windows')
    subprocess.Popen([str(path)], shell=False, close_fds=True)
