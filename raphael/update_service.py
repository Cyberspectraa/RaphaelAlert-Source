"""On-demand HTTPS public-release checks and verified installer download.

No background polling, shell execution, or Windows Security changes. The
GitHub-published checksum confirms integrity, not independent publisher identity.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from update_client import RELEASE_API, Release, UpdateRejected, parse_release

MAX_METADATA_BYTES = 128 * 1024
ALLOWED_ASSET_HOSTS = frozenset(('github.com', 'release-assets.githubusercontent.com'))
MAX_REDIRECTS = 3


def _origin(url: str, allowed_hosts: frozenset[str]):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.hostname not in allowed_hosts
            or parts.username or parts.password or parts.port not in (None, 443)
            or parts.fragment):
        raise UpdateRejected('Update address is not on an approved HTTPS host')
    return parts


class StrictReleaseRedirect(HTTPRedirectHandler):
    def __init__(self):
        self.hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self.hops >= MAX_REDIRECTS:
            raise UpdateRejected('Too many update download redirects')
        old = _origin(req.full_url, ALLOWED_ASSET_HOSTS)
        new = _origin(newurl, ALLOWED_ASSET_HOSTS)
        if new.hostname != 'release-assets.githubusercontent.com' or old.hostname not in ALLOWED_ASSET_HOSTS:
            raise UpdateRejected('Unexpected update download redirect')
        self.hops += 1
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_latest(installed_version: str) -> Release | None:
    """Read release metadata only after a user requests an update check."""
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *_args, **_kwargs):
            raise UpdateRejected('Release endpoint redirected unexpectedly')

    opener = build_opener(NoRedirect())
    request = Request(RELEASE_API, headers={'User-Agent': 'Raphael-TTS-Updates', 'Accept': 'application/vnd.github+json'})
    try:
        with opener.open(request, timeout=12) as response:
            if response.geturl() != RELEASE_API or response.status != 200:
                raise UpdateRejected('Unexpected release endpoint response')
            raw = response.read(MAX_METADATA_BYTES + 1)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise UpdateRejected('Could not check GitHub release information') from exc
    except (OSError, URLError) as exc:
        raise UpdateRejected('Could not reach GitHub to check for updates') from exc
    if len(raw) > MAX_METADATA_BYTES:
        raise UpdateRejected('Release information is too large')
    try:
        payload = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeError) as exc:
        raise UpdateRejected('Invalid release information') from exc
    try:
        return parse_release(payload, installed_version)
    except UpdateRejected as exc:
        if str(exc) == 'No newer release':
            return None
        raise


def _check_release(release: Release) -> None:
    if not isinstance(release, Release):
        raise UpdateRejected('Invalid update record')
    if release.name != f'Raphael-Setup-{release.version}.exe' or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', release.version):
        raise UpdateRejected('Unexpected installer filename')
    expected = f'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v{release.version}/{release.name}'
    if release.url != expected:
        raise UpdateRejected('Unexpected installer source')
    if type(release.size) is not int or not 1 <= release.size <= 500_000_000:
        raise UpdateRejected('Unexpected installer size')
    if not isinstance(release.sha256, str) or not re.fullmatch('[0-9a-fA-F]{64}', release.sha256):
        raise UpdateRejected('Invalid installer checksum')


def _expected_path(release: Release, path: Path, updates_dir: Path) -> Path:
    """Reject alternate paths and links before reading or launching an update."""
    _check_release(release)
    root = Path(updates_dir).resolve()
    destination = root / release.name
    candidate = Path(path)
    # Windows absolute() may retain an 8.3 alias or a differently cased path,
    # while resolve() canonicalizes it. Reject a file symlink BEFORE resolving.
    if candidate.is_symlink() or candidate.resolve() != destination.resolve():
        raise UpdateRejected('Installer is not the approved cached file')
    return destination


def verify_cached(release: Release, path: Path, updates_dir: Path | None = None) -> bool:
    """Verify the exact cached EXE path, byte count, and digest every time."""
    path = Path(path)
    destination = _expected_path(release, path, updates_dir if updates_dir is not None else path.parent)
    if not destination.is_file():
        return False
    try:
        if destination.stat().st_size != release.size:
            return False
        digest = hashlib.sha256()
        with destination.open('rb') as stream:
            for chunk in iter(lambda: stream.read(128 * 1024), b''):
                digest.update(chunk)
        return digest.hexdigest() == release.sha256.lower()
    except OSError:
        return False


def download_verified(release: Release, updates_dir: Path, cancel: Callable[[], bool] | None = None) -> Path:
    """Reuse only a freshly verified cached file; otherwise atomically download.

    Cancellation and failure never expose an executable or execute one.
    """
    _check_release(release)
    updates_dir = Path(updates_dir).resolve()
    updates_dir.mkdir(parents=True, exist_ok=True)
    destination = updates_dir / release.name
    _expected_path(release, destination, updates_dir)
    if cancel is not None and cancel():
        raise UpdateRejected('Update download cancelled')
    if verify_cached(release, destination, updates_dir):
        return destination
    # Never leave a corrupted old EXE visible if a replacement fails.
    if destination.exists():
        try:
            destination.unlink()
        except OSError as exc:
            raise UpdateRejected('Could not remove an invalid cached installer') from exc

    req = Request(release.url, headers={'User-Agent': 'Raphael-TTS-Updates'})
    fd, part = tempfile.mkstemp(prefix='raphael-update-', suffix='.part', dir=updates_dir)
    try:
        with os.fdopen(fd, 'wb') as stream:
            fd = -1
            opener = build_opener(StrictReleaseRedirect())
            with opener.open(req, timeout=30) as response:
                final = _origin(response.geturl(), ALLOWED_ASSET_HOSTS)
                if final.hostname != 'release-assets.githubusercontent.com' and response.geturl() != release.url:
                    raise UpdateRejected('Unexpected installer download destination')
                if response.status != 200:
                    raise UpdateRejected('Installer download was not successful')
                digest, count = hashlib.sha256(), 0
                while True:
                    if cancel is not None and cancel():
                        raise UpdateRejected('Update download cancelled')
                    chunk = response.read(min(128 * 1024, release.size + 1 - count))
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > release.size:
                        raise UpdateRejected('Installer exceeds published size')
                    stream.write(chunk)
                    digest.update(chunk)
                if cancel is not None and cancel():
                    raise UpdateRejected('Update download cancelled')
                if count != release.size or digest.hexdigest() != release.sha256.lower():
                    raise UpdateRejected('Installer size or checksum does not match the release')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(part, destination)
        return destination
    except (HTTPError, URLError, OSError) as exc:
        raise UpdateRejected('Installer could not be downloaded safely') from exc
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            Path(part).unlink(missing_ok=True)
        except OSError:
            pass
