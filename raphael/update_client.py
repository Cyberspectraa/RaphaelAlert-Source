"""Validated release metadata. No background poller, network call, or installer execution.

This module is deliberately dormant until the Windows install/security acceptance gate.
Release hashes from the same GitHub account are integrity checks, not publisher authentication.
"""
from dataclasses import dataclass
import re
from urllib.parse import urlsplit

REPOSITORY = 'Cyberspectraa/RaphaelAlert'
RELEASE_API = 'https://api.github.com/repos/Cyberspectraa/RaphaelAlert/releases/latest'
VERSION = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+$')

class UpdateRejected(ValueError):
    pass

@dataclass(frozen=True)
class Release:
    version: str
    name: str
    url: str
    size: int
    sha256: str


def version_tuple(value: str) -> tuple[int,int,int]:
    if not isinstance(value,str) or not VERSION.fullmatch(value) or len(value)>32:
        raise UpdateRejected('Unsupported release version')
    return tuple(int(part) for part in value.split('.'))


def compare_versions(candidate: str, installed: str) -> bool:
    return version_tuple(candidate)>version_tuple(installed)


def parse_release(payload: dict, installed_version: str) -> Release:
    """Reject untrusted version, file name, origin and integrity metadata."""
    if not isinstance(payload,dict) or payload.get('draft') is not False or payload.get('prerelease') is not False:
        raise UpdateRejected('Release is not a published stable release')
    tag=payload.get('tag_name')
    if not isinstance(tag,str) or not tag.startswith('v'):
        raise UpdateRejected('Missing release tag')
    version=tag[1:]
    if not compare_versions(version,installed_version):
        raise UpdateRejected('No newer release')
    filename=f'Raphael-Setup-{version}.exe'
    items=payload.get('assets')
    if not isinstance(items,list) or len(items)!=1 or not isinstance(items[0],dict):
        raise UpdateRejected('Expected one installer asset')
    item=items[0]
    if item.get('name')!=filename:
        raise UpdateRejected('Unexpected asset name')
    size=item.get('size')
    if type(size) is not int or not 1<=size<=500_000_000:
        raise UpdateRejected('Invalid download size')
    url=item.get('browser_download_url')
    if not isinstance(url,str):raise UpdateRejected('Missing asset URL')
    parsed=urlsplit(url)
    expected=f'/{REPOSITORY}/releases/download/{tag}/{filename}'
    if parsed.scheme!='https' or parsed.netloc!='github.com' or parsed.path!=expected or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise UpdateRejected('Unexpected release download origin or path')
    body=payload.get('body')
    if not isinstance(body,str):raise UpdateRejected('Missing release notes')
    hashes=re.findall(r'(?im)^Installer SHA-256:\s*([0-9a-f]{64})\s*$',body)
    if len(hashes)!=1:raise UpdateRejected('Missing or ambiguous asset checksum')
    return Release(version,filename,url,size,hashes[0].lower())
