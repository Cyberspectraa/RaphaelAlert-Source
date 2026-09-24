"""Manually approved draft-first publisher for the public installer-only repo.

The API credential belongs only in a protected Actions environment secret.
Never pass arbitrary URLs or shell commands from release metadata.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from raphael.update_client import version_tuple, UpdateRejected

PUBLIC_REPO = 'Cyberspectraa/RaphaelAlert'
API = f'https://api.github.com/repos/{PUBLIC_REPO}'
MAX_RESPONSE = 256 * 1024

class ReleasePublishError(RuntimeError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        raise ReleasePublishError('GitHub release API redirected unexpectedly')

class GitHubReleaseAPI:
    """Fixed-origin GitHub API adapter. Never logs its token."""
    def __init__(self, token: str):
        if not token or not isinstance(token, str):
            raise ReleasePublishError('Protected public-release credential is missing')
        self._token = token
        self._opener = build_opener(NoRedirect())

    def _request(self, method: str, url: str, data: bytes | None = None, binary=False):
        if not (url.startswith(API + '/') or url.startswith('https://uploads.github.com/repos/' + PUBLIC_REPO + '/releases/')):
            raise ReleasePublishError('Unexpected GitHub API endpoint')
        headers = {'Authorization': f'Bearer {self._token}',
                   'User-Agent': 'Raphael-Approved-Release',
                   'Accept': 'application/vnd.github+json',
                   'X-GitHub-Api-Version': '2022-11-28'}
        if data is not None:
            headers['Content-Type'] = 'application/octet-stream' if binary else 'application/json'
        request = Request(url, data=data, method=method, headers=headers)
        try:
            with self._opener.open(request, timeout=80) as response:
                if response.geturl() != url or response.status not in (200, 201):
                    raise ReleasePublishError('Unexpected GitHub API response')
                body = response.read(MAX_RESPONSE + 1)
        except HTTPError as exc:
            if method == 'GET' and exc.code == 404:
                return None
            raise ReleasePublishError(f'GitHub release API failed with HTTP {exc.code}') from None
        except (OSError, URLError) as exc:
            raise ReleasePublishError('Could not complete GitHub release request') from exc
        if len(body) > MAX_RESPONSE:
            raise ReleasePublishError('GitHub API response was too large')
        try:
            return json.loads(body.decode('utf-8'))
        except (UnicodeError, ValueError) as exc:
            raise ReleasePublishError('Invalid GitHub API response') from exc

    def latest_version(self) -> str | None:
        result = self._request('GET', API + '/releases/latest')
        if result is None:
            return None
        tag = result.get('tag_name') if isinstance(result, dict) else None
        if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag):
            raise ReleasePublishError('Public latest release has an invalid version tag')
        return tag[1:]

    def tag_exists(self, tag: str) -> bool:
        return self._request('GET', API + '/git/ref/tags/' + tag) is not None

    def release_exists(self, tag: str) -> bool:
        return self._request('GET', API + '/releases/tags/' + tag) is not None

    def create_draft(self, metadata: dict) -> dict:
        body = {'tag_name': metadata['tag'], 'target_commitish': 'main',
                'name': 'Raphael ' + metadata['tag'], 'body': metadata['body'],
                'draft': True, 'prerelease': False}
        result = self._request('POST', API + '/releases', json.dumps(body).encode('utf-8'))
        if not isinstance(result, dict) or result.get('draft') is not True or result.get('tag_name') != metadata['tag'] or type(result.get('id')) is not int:
            raise ReleasePublishError('GitHub did not return the expected draft release')
        return result

    def upload_asset(self, release_id: int, installer: Path, name: str) -> dict:
        # The compiled installer is currently around 26 MB; cap size before reading.
        if installer.stat().st_size > 500_000_000:
            raise ReleasePublishError('Installer exceeds the allowed upload size')
        url = (f'https://uploads.github.com/repos/{PUBLIC_REPO}/releases/{release_id}/assets?name={name}')
        result = self._request('POST', url, installer.read_bytes(), binary=True)
        if not isinstance(result, dict):
            raise ReleasePublishError('Unexpected uploaded asset record')
        return result

    def list_assets(self, release_id: int) -> list:
        result = self._request('GET', API + f'/releases/{release_id}/assets?per_page=100')
        if not isinstance(result, list):
            raise ReleasePublishError('Could not verify uploaded release assets')
        return result

    def publish(self, release_id: int) -> dict:
        result = self._request('PATCH', API + f'/releases/{release_id}',
                               json.dumps({'draft': False}).encode('utf-8'))
        if not isinstance(result, dict):
            raise ReleasePublishError('GitHub did not confirm published release')
        return result


def _verify_final_installer(metadata: dict, installer: Path) -> None:
    tag = metadata.get('tag')
    if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag) or len(tag) > 34:
        raise ReleasePublishError('Invalid requested stable release version')
    name = f'Raphael-Setup-{tag[1:]}.exe'
    if metadata.get('asset_name') != name or installer.name != name or installer.is_symlink() or not installer.is_file():
        raise ReleasePublishError('Installer filename/version mismatch')
    size = installer.stat().st_size
    if type(metadata.get('size')) is not int or not 1 <= size <= 500_000_000 or size != metadata['size']:
        raise ReleasePublishError('Installer byte count changed after metadata generation')
    digest = hashlib.sha256()
    with installer.open('rb') as source:
        for chunk in iter(lambda: source.read(128 * 1024), b''):
            digest.update(chunk)
    sha = digest.hexdigest()
    if metadata.get('sha256') != sha:
        raise ReleasePublishError('Installer digest changed after metadata generation')
    body = metadata.get('body')
    if not isinstance(body, str) or body.count('Installer SHA-256:') != 1 or f'Installer SHA-256: {sha}' not in body.splitlines():
        raise ReleasePublishError('Release notes do not contain the exact installer digest')


def publish_release(metadata: dict, installer: Path, api: GitHubReleaseAPI) -> str:
    """Fail closed before any public write; upload draft, verify, then publish."""
    if not isinstance(metadata, dict):
        raise ReleasePublishError('Invalid release metadata')
    installer = Path(installer)
    _verify_final_installer(metadata, installer)
    version = metadata['tag'][1:]
    latest = api.latest_version()
    try:
        if latest is not None and version_tuple(version) <= version_tuple(latest):
            raise ReleasePublishError('Requested version is not newer than the latest public release')
    except UpdateRejected as exc:
        raise ReleasePublishError('Invalid public version information') from exc
    if api.tag_exists(metadata['tag']) or api.release_exists(metadata['tag']):
        raise ReleasePublishError('Release tag already exists; never overwrite an existing version')
    draft = api.create_draft(metadata)
    release_id = draft['id']
    # Every failure after this point deliberately leaves the release as a draft.
    asset = api.upload_asset(release_id, installer, metadata['asset_name'])
    assets = api.list_assets(release_id)
    if len(assets) != 1 or asset.get('name') != metadata['asset_name'] or asset.get('size') != metadata['size']:
        raise ReleasePublishError('Uploaded asset differs from approved installer; release remains draft')
    if any(item.get('name') != metadata['asset_name'] or item.get('size') != metadata['size'] or item.get('state') != 'uploaded' for item in assets):
        raise ReleasePublishError('GitHub asset readback failed; release remains draft')
    if any(item.get('digest') and item['digest'] != 'sha256:' + metadata['sha256'] for item in assets):
        raise ReleasePublishError('GitHub asset digest mismatch; release remains draft')
    _verify_final_installer(metadata, installer)
    result = api.publish(release_id)
    expected_url = f'https://github.com/{PUBLIC_REPO}/releases/tag/{metadata["tag"]}'
    if result.get('draft') is not False or result.get('prerelease') is not False or result.get('html_url') != expected_url:
        raise ReleasePublishError('Public release could not be verified after publishing')
    return expected_url


def main() -> None:
    parser = argparse.ArgumentParser(description='Publish a manually approved Raphael installer')
    parser.add_argument('--metadata', type=Path, required=True)
    parser.add_argument('--installer', type=Path, required=True)
    args = parser.parse_args()
    token = os.environ.get('RAPHAEL_PUBLIC_RELEASE_TOKEN', '')
    metadata = json.loads(args.metadata.read_text(encoding='utf-8'))
    url = publish_release(metadata, args.installer, GitHubReleaseAPI(token))
    print('Published approved installer-only release: ' + url)

if __name__ == '__main__':
    main()
