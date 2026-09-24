# Raphael: Windows installation and verified updates

Date: 2026-09-24
Status: Draft for owner review — not implemented

## Goal and constraints

Keep the known-working v4.47.1 background-only Raphael behaviour while making it a conventional installed, updatable Windows 11 x64 app. The user should install once, then approve updates from within Raphael rather than manually extracting ZIP files. Keep TikFinity as the existing local event provider; do not add an AI server, background daemon, or unrelated features. Preserve voice, virtual audio-device routing, overlay, tray menu, and local settings. Do not enable Windows sign-in autostart without the user's choice. Do not interrupt a live stream for an update.

## Repository boundary

- `Cyberspectraa/RaphaelAlert-Source` (private) holds audited application source, tests, pinned dependencies, reproducible Windows build instructions, installer definitions, and CI workflows. Never commit a pre-existing `.venv`, logs, generated installers, local configuration, tokens, credentials, or personal paths. Private GitHub access is still not a safe place for secrets.
- `Cyberspectraa/RaphaelAlert` (public) holds only approved release installers, versioned release notes, publicly shareable build information, and update manifests/checksums. Never mirror full source code or private CI logs to this repository.
- Explicit release approval is required before publishing a binary to the public repository.

## Baseline and security gate

Use the working v4.47.1 source as the functional baseline, not the quarantined v4.47.2 installer or its bespoke self-extraction code. Audit source and bundled dependencies for unexpected executables, secrets and unwanted behaviour. Reconstruct the environment from a reviewed, pinned dependency list on a clean Windows runner. The previous Defender `Trojan:Win32/Sabsik.FL.A!ml` detection is unresolved: do not claim a false positive and do not advise bypassing Windows Security. Record scanner outcomes. If a detection recurs, stop publication, investigate the exact affected file and submit for vendor review where appropriate; changing packers simply to evade detection is not a release strategy.

## Build and installation

1. Build on a clean Windows x64 machine/runner with a fixed, supported Python version. Run unit tests before packaging.
2. Package an `onedir` desktop application, preferably with a conventional Python-to-executable bundler, including the Python runtime and only necessary dependencies and assets. Do not package the old virtual environment or rely on a user-specific Python path. Validate native SAPI speech, pywin32, audio devices, tray, and transparent overlay on Windows; if packaging proves incompatible, choose a conventional installed runtime rather than pretending the output is standalone.
3. Use an established installer builder (proposed: Inno Setup) to make a normal per-user installation at `%LOCALAPPDATA%\Programs\Raphael`, Start-menu/optional desktop shortcuts, Installed Apps uninstall entry, and a stable application path. Installers must not contain the previous custom embedded-ZIP extractor.
4. Install and uninstall should not delete `%LOCALAPPDATA%\RaphaelTTS` user settings by default. Use an application identity and paths consistent across releases. Do not require elevation for a per-user install. An installed Raphael instance must be stopped cleanly before replacing app files; otherwise postpone the update.
5. Default `Raphael.exe` launch remains hidden-to-tray; provide Open Controls and Exit via tray. Prevent duplicate Raphael processes/duplicate event handlers on repeated launch. Keep login autostart off by default, allowing an explicit opt-in.

## Update model

Phase A: deliver and smoke-test a conventional installer and manual upgrades without any network auto-update feature. Confirm first install, upgrade, uninstall, reboot, rollback and settings retention on the owner's Windows machine before declaring the release stable.

Phase B: add a small in-process update checker, not a separate resident service. Check only the allowlisted HTTPS release endpoint in `Cyberspectraa/RaphaelAlert`; compare strictly parsed version numbers; show version, release notes and an Install update choice. Never silently download/execute an installer or force an update during speech/active livestream. Download only after approval into a temporary location and verify the intended published file's expected SHA-256 and size before offering installation. SHA-256 alongside the release checks accidental corruption but is not independent proof of publisher identity if a release account is compromised; maintain the trust boundary through allowlisted release origin and, for stronger assurance, a separately controlled signing key and verifiable release manifest/code signing when available. No generic arbitrary URL or shell-command field is accepted from an update manifest.

At installation time, ask Raphael to exit through its existing shutdown path; the external standard installer performs replacement after the process ends, preserving settings. On failure, report the error and leave the previous working installation where possible; retain the previous installer/release for manual rollback. Never update the running EXE in-place.

## Verification and release gate

- Source/test checks: event priorities and freshness, speech queue, background launch and tray behaviour, duplicate-instance prevention, settings migration, and updater rejection of malformed versions, unexpected asset names, incorrect hashes, non-HTTPS or unexpected origins.
- On-Windows smoke tests: clean install without preinstalled Python, launch-to-tray, selected WASAPI output, SAPI voice, visual overlay, TikFinity connection/recovery, close/relaunch, settings persistence across upgrade, cancellation while streaming, uninstall and rollback.
- Inspect binary provenance, review dependencies, run updated malware scans on both unpacked binaries and installer, and do not publish a detected build without resolving the detection.
- Publish only an owner-approved versioned installer, release notes, and checksum/manifest to the public repo; leave source private. No claim of security verification or Windows runtime success without actual corresponding evidence.

## Delivery sequence

1. Audit/clean v4.47.1 source; establish private source tree and tests (without the old `.venv` or personal settings).
2. Establish a repeatable Windows build and self-contained application; verify native integrations.
3. Produce a conventional per-user installer; test clean install and in-place upgrade manually.
4. Add opt-in in-app update checks and safe handoff to the approved installer; test rejection and rollback paths.
5. Release publicly only after the security and Windows smoke-test gates pass.

## Explicit exclusions

No auto-installs during streaming, no auto-start without opt-in, no public application source, no custom self-extracting installation stub, no blanket antivirus exclusions, no added AI/web servers, and no requirement to install a separate Python distribution on the target PC.
