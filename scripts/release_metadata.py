"""Compute public release metadata from the exact already-scanned installer bytes."""
from __future__ import annotations
import hashlib
from pathlib import Path
import re
from urllib.parse import urlsplit

VERSION_PATTERN = re.compile(r'(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z')


def parse_version(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or len(value) > 32 or not VERSION_PATTERN.fullmatch(value):
        raise ValueError('Release version must be a stable X.Y.Z without leading zeros')
    return tuple(int(x) for x in value.split('.'))


def build_release(version: str, installer: Path, latest_version: str | None,
                  provenance: dict[str, str]) -> dict:
    newer = parse_version(version)
    if latest_version is not None and newer <= parse_version(latest_version):
        raise ValueError('Release version must be newer than the latest stable release')
    installer = Path(installer)
    name = f'Raphael-Setup-{version}.exe'
    if installer.name != name or installer.is_symlink() or not installer.is_file():
        raise ValueError('Unexpected installer filename or missing installer')
    run_url = provenance.get('run_url')
    if run_url is not None:
        parts = urlsplit(run_url)
        if (parts.scheme != 'https' or parts.netloc != 'github.com' or
                not re.fullmatch(r'/Cyberspectraa/RaphaelAlert-Source/actions/runs/[0-9]+', parts.path)
                or parts.query or parts.fragment):
            raise ValueError('Unexpected build provenance')
    size, sha = 0, hashlib.sha256()
    with installer.open('rb') as stream:
        for chunk in iter(lambda: stream.read(128 * 1024), b''):
            size += len(chunk)
            if size > 500_000_000:
                raise ValueError('Installer is too large')
            sha.update(chunk)
    if size == 0:
        raise ValueError('Installer is empty')
    digest = sha.hexdigest()
    body = (f'## Raphael v{version}\n\n'
            'Windows installer for Raphael TTS / Raphael Alert.\n\n'
            'Install over your existing version after finishing your livestream and exiting Raphael. '
            'Your user settings are kept.\n\n'
            f'Installer SHA-256: {digest}\n\n'
            'Built using private Windows CI with blocking tests and Microsoft Defender scans. '
            'The installer is unsigned; checksums verify integrity, not publisher identity. '
            'The application source is not distributed in this release.\n')
    return {'tag': 'v' + version, 'version': version, 'asset_name': name,
            'size': size, 'sha256': digest, 'body': body}
