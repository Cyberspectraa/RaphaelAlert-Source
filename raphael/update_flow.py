"""Small, UI-independent state machine for an on-demand installer download."""
from dataclasses import dataclass
from pathlib import Path
from update_client import Release

@dataclass
class UpdateFlow:
    status: str = 'idle'
    release: Release | None = None
    path: Path | None = None
    error: str = ''

    @property
    def can_install(self) -> bool:
        return self.status == 'ready' and self.release is not None and self.path is not None

    def begin(self) -> bool:
        if self.status in ('checking', 'downloading', 'installing'):
            return False
        self.status, self.release, self.path, self.error = 'checking', None, None, ''
        return True

    def start_download(self):
        if self.status != 'checking':
            raise RuntimeError('Download was not requested from an update check')
        self.status = 'downloading'

    def set_ready(self, release: Release, path: Path):
        if self.status != 'downloading':
            raise RuntimeError('Installer was not downloaded by this check')
        self.status, self.release, self.path, self.error = 'ready', release, Path(path), ''

    def fail(self, message: str):
        self.status, self.release, self.path, self.error = 'error', None, None, str(message)

    def reset(self):
        self.status, self.release, self.path, self.error = 'idle', None, None, ''
