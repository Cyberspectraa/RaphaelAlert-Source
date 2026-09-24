"""Pure in-process state for user-requested updates; no network or UI calls."""
from __future__ import annotations
from pathlib import Path


class UpdateFlow:
    def __init__(self):
        self.state = 'idle'
        self.ready_version: str | None = None
        self.ready_path: Path | None = None
        self.error: str | None = None

    def begin(self) -> bool:
        if self.state in ('checking', 'downloading'):
            return False
        self.state = 'checking'
        self.ready_version = None
        self.ready_path = None
        self.error = None
        return True

    def start_download(self) -> None:
        if self.state != 'checking':
            raise RuntimeError('Download may start only after a check')
        self.state = 'downloading'

    def set_ready(self, version: str, path: Path) -> None:
        if self.state != 'downloading' or not version or not isinstance(path, Path):
            raise RuntimeError('Only a verified download may be marked ready')
        self.state = 'ready'
        self.ready_version = version
        self.ready_path = path

    def fail(self, message: str) -> None:
        self.reset()
        self.state = 'error'
        self.error = message

    def reset(self) -> None:
        self.state = 'idle'
        self.ready_version = None
        self.ready_path = None
        self.error = None
