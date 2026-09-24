"""Draft-first, explicitly approved publication of ONE Raphael Windows EXE.

The private workflow supplies a narrowly scoped public-repo credential only to
its protected publishing job. This script does not run on a developer PC.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from release_metadata import build_release

PUBLIC_REPO = 'Cyberspectraa/RaphaelAlert'
API = f'https://api.github.com/repos/{PUBLIC_REPO}'


def publish_release(metadata: dict, installer: Path, api) -> str:
    """Leave draft unpublished on any upload/asset verification failure."""
    installer = Path(installer)
    latest = api.latest_version()
    expected = build_release(metadata['version'], installer, latest, {})
    if metadata != expected:
        raise ValueError('Release details do not match the final installer bytes')
    if api.release_exists(expected['tag']):
        raise ValueError('Tag or release already exists; refusing to overwrite')
    release_id = api.create_draft(expected)
    asset = api.upload_asset(release_id, installer, expected['asset_name'])
    if (asset.get('name') != expected['asset_name'] or asset.get('size') != expected['size']
            or asset.get('state') != 'uploaded'):
        raise ValueError('Uploaded installer metadata does not match; draft left unpublished')
    assets = api.list_assets(release_id)
    if (len(assets) != 1 or assets[0].get('name') != expected['asset_name']
            or assets[0].get('size') != expected['size'] or assets[0].get('state') != 'uploaded'):
        raise ValueError('Public release assets incomplete; draft left unpublished')
    return api.make_public(release_id)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        raise ValueError('GitHub API redirected unexpectedly')


class GitHubReleaseAPI:
    """Fixed GitHub endpoints; no URLs or commands come from release metadata."""
    def __init__(self, token: str):
        if not token:
            raise ValueError('Protected publishing credential is unavailable')
        self._token = token
        self._opener = build_opener(_NoRedirect())

    def _request(self, method: str, url: str, payload: dict | bytes | None = None,
                 content_type: str = 'application/vnd.github+json', allow_404: bool = False):
        if not (url.startswith(API + '/') or url.startswith(f'https://uploads.github.com/repos/{PUBLIC_REPO}/releases/')):
            raise ValueError('GitHub operation addressed an unexpected repository')
        body = json.dumps(payload).encode('utf-8') if isinstance(payload, dict) else payload
        req = Request(url, data=body, method=method, headers={
            'Authorization': 'Bearer ' + self._token,
            'Accept': 'application/vnd.github+json',
            'Content-Type': content_type,
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'Raphael-Approved-Windows-Release',
        })
        try:
            with self._opener.open(req, timeout=45) as response:
                raw = response.read(512 * 1024 + 1)
                if len(raw) > 512 * 1024:
                    raise ValueError('GitHub response exceeds limit')
                return json.loads(raw.decode('utf-8'))
        except HTTPError as exc:
            if exc.code == 404 and allow_404:
                return None
            raise RuntimeError(f'GitHub API returned HTTP {exc.code}') from None

    def latest_version(self) -> str | None:
        result = self._request('GET', API + '/releases/latest', allow_404=True)
        if result is None:
            return None
        tag = result.get('tag_name', '')
        if not isinstance(tag, str) or not tag.startswith('v'):
            raise ValueError('Latest public release tag invalid')
        return tag[1:]

    def release_exists(self, tag: str) -> bool:
        escaped = quote(tag, safe='')
        return (self._request('GET', API + '/releases/tags/' + escaped, allow_404=True) is not None
                or self._request('GET', API + '/git/ref/tags/' + escaped, allow_404=True) is not None)

    def create_draft(self, metadata: dict) -> int:
        result = self._request('POST', API + '/releases', {
            'tag_name': metadata['tag'], 'target_commitish': 'main',
            'name': f'Raphael {metadata["tag"]}', 'body': metadata['body'],
            'draft': True, 'prerelease': False, 'generate_release_notes': False,
        })
        return int(result['id'])

    def upload_asset(self, release_id: int, path: Path, name: str) -> dict:
        url = f'https://uploads.github.com/repos/{PUBLIC_REPO}/releases/{release_id}/assets?name={quote(name, safe="")}'
        return self._request('POST', url, path.read_bytes(), 'application/octet-stream')

    def list_assets(self, release_id: int) -> list[dict]:
        return self._request('GET', API + f'/releases/{release_id}/assets?per_page=100')

    def make_public(self, release_id: int) -> str:
        return self._request('PATCH', API + f'/releases/{release_id}', {'draft': False})['html_url']


def main():
    parser = argparse.ArgumentParser(description='Publish an approved and scanned Raphael installer')
    parser.add_argument('--version', required=True)
    parser.add_argument('--installer', type=Path, required=True)
    args = parser.parse_args()
    api = GitHubReleaseAPI(os.environ.get('RAPHAEL_PUBLIC_RELEASE_TOKEN', ''))
    metadata = build_release(args.version, args.installer, api.latest_version(), {})
    url = publish_release(metadata, args.installer, api)
    print('Published approved installer at ' + url)


if __name__ == '__main__':
    main()
