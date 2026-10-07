"""Build public metadata from the final, scanned installer bytes.

A checksum in the same GitHub release verifies integrity, not publisher identity.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
from raphael.update_client import UpdateRejected, version_tuple


def parse_version(value: str) -> tuple[int, int, int]:
    return version_tuple(value)


def build_release(version: str, installer: Path, latest_version: str | None,
                  provenance: dict[str, str]) -> dict:
    current = parse_version(version)
    if latest_version is not None and current <= parse_version(latest_version):
        raise UpdateRejected('Refusing to overwrite or downgrade an existing public version')
    if not isinstance(provenance, dict):
        raise UpdateRejected('Invalid release provenance')
    if set(provenance) - {'build_date', 'test_count'}:
        raise UpdateRejected('Unexpected provenance field')
    date = provenance.get('build_date', '')
    count = provenance.get('test_count', '')
    if date and not re.fullmatch(r'20\d\d-\d\d-\d\d', date):
        raise UpdateRejected('Invalid public build date')
    if count and (not re.fullmatch(r'[1-9][0-9]{0,3}', count) or int(count) > 5000):
        raise UpdateRejected('Invalid public test count')
    installer = Path(installer)
    expected_name = f'Raphael-Setup-{version}.exe'
    if installer.name != expected_name or installer.is_symlink() or not installer.is_file():
        raise UpdateRejected('Installer path/version does not match release')
    size = installer.stat().st_size
    if size < 1 or size > 500_000_000:
        raise UpdateRejected('Invalid compiled installer size')
    digest = hashlib.sha256()
    with installer.open('rb') as stream:
        for chunk in iter(lambda: stream.read(128 * 1024), b''):
            digest.update(chunk)
    sha = digest.hexdigest()
    notes = [f'Raphael v{version}', '',
             'Windows installer for Raphael TTS / Raphael Alert.',
             'Install updates when you are finished livestreaming; existing settings are preserved.',
             'Installer currently unsigned; follow Windows Security warnings.']
    if date:
        notes.append(f'Build date: {date}')
    if count:
        notes.append(f'Automated tests: {count}')
    if version == '4.49.2':
        notes.extend(['', 'What is new in v4.49.2:',
                      '- Connect Twitch alongside TikFinity using browser-assisted sign-in.',
                      '- Enable individual Twitch alerts for follows, subscriptions, gifted subscriptions, incoming raids and Cheers/Bits.',
                      '- Twitch alerts share the existing Raphael speech and visual alert queue.',
                      '- Custom channel-point rewards require an eligible channel and explicit selection; they were unavailable on the account used for pre-release tests.',
                      '', 'Testing and limitations:',
                      '- The owner-tested installer passed local upgrade, follow-test speech/overlay, restart and 17 built-in diagnostics.',
                      '- Genuine incoming live Twitch event delivery remains unverified; a local test is not proof of a real event.',
                      '- Rollback and uninstall were not exercised during pre-release testing.'])
    elif version == '4.50.0':
        notes.extend(['', 'What is new in v4.50.0:',
                      '- Added unified assistant personas: Default, Raphael and Hyperactive Robot.',
                      '- Added Precise, Balanced and Characterful persona expression across TikTok and Twitch alerts.',
                      '- Persona selection now controls alert wording, voice behaviour, voice processing and capture visual automatically.',
                      '- Added Light, Dark, System and Raphael application appearance modes.',
                      '- Added Default persona Female/Male voice selection using modern Windows voices, plus Windows UK voice setup and refresh controls.',
                      '- Tuned Hyperactive Robot toward a lighter, forward male comic-robot voice with original dialogue and restrained robot processing.',
                      '- Added the official Raphael application icon across the EXE, title bar, taskbar, tray and installer.',
                      '- Fixed voice-reactive visual movement, the native Windows title-bar icon and disabled update-button styling.',
                      '- Returned Raphael to a single-user settings model with safe migration from temporary private v4.50 profile builds.',
                      '', 'Testing and limitations:',
                      '- The owner tested the private v4.50 Windows candidate, including persona switching, persona visuals and voice-reactive movement.',
                      '- Private CI unit tests, Windows build checks, source audit and Windows Defender runner scanning passed before release preparation.',
                      '- Genuine incoming live Twitch event delivery remains unverified; local tests are not proof of a real incoming event.',
                      '- Rollback and uninstall were not re-exercised specifically for v4.50.0.'])
    elif version == '4.51.0':
        notes.extend(['', 'What is new in v4.51.0:',
                      '- Retired the old Windows Auto Start feature completely.',
                      '- Existing Raphael Run, legacy Task Scheduler and VBS Auto Start entries are removed automatically on launch.',
                      '- Removed obsolete Auto Start registration, repair, delayed-launch, CLI and diagnostic code.',
                      '- Clarified stream readiness wording so preparing TikFinity after Raphael opens is not confused with Windows Auto Start.',
                      '- Removed obsolete standalone diagnostic, one-time source-import and v4.49.2-specific release tooling.',
                      '- Removed stale applied patch artifacts and retired release-candidate tests while keeping the guarded current release pipeline.',
                      '- Cleaned unused install-root state and stale maintenance comments without changing current personas, voices, visuals, themes, TikTok/Twitch or updater behaviour.',
                      '', 'Testing and limitations:',
                      '- The owner tested the private v4.51 Windows cleanup candidate and confirmed the app appears to be working normally.',
                      '- Private CI unit tests, Windows build checks, source audit and Windows Defender runner scanning passed before release preparation.',
                      '- Genuine incoming live Twitch event delivery remains unverified; local tests are not proof of a real incoming event.',
                      '- Rollback and uninstall were not re-exercised specifically for v4.51.0.'])
    notes.extend(['', f'Installer SHA-256: {sha}'])
    return {'tag': f'v{version}', 'asset_name': expected_name, 'size': size,
            'sha256': sha, 'body': '\n'.join(notes)}


def main() -> None:
    parser = argparse.ArgumentParser(description='Create public installer release metadata')
    parser.add_argument('--version', required=True)
    parser.add_argument('--installer', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--latest-version')
    parser.add_argument('--build-date', default='')
    parser.add_argument('--test-count', default='')
    args = parser.parse_args()
    metadata = build_release(args.version, args.installer, args.latest_version,
                             {'build_date': args.build_date, 'test_count': args.test_count})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print(f"Prepared metadata for {metadata['tag']} (installer SHA-256: {metadata['sha256']})")


if __name__ == '__main__':
    main()
