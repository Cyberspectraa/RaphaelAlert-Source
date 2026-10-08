"""Stable read-only bundle paths and per-user mutable storage."""
import os
import sys
from pathlib import Path


def resource_root() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(getattr(sys, '_MEIPASS', Path(sys.executable).parent)).resolve()
    return Path(__file__).resolve().parent.parent


def install_root() -> Path:
    return Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else resource_root()


def user_data_root() -> Path:
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'RaphaelTTSDev'
    return Path.home() / '.local' / 'share' / 'RaphaelTTSDev'
