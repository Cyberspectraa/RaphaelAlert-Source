# Raphael v4.49.2 — private release readiness

Prepared 2026-09-25. **Preparation only: not approval to merge, tag, or publicly publish.** Feature branch `feature/v4.49.2-twitch-integration` and private draft PR #10 remain the review surface. Public v4.49.1 remains unchanged until separately approved.

## Owner-tested exact installer

- **Installer source:** private Windows candidate run `36078532033`, source SHA `fd7e3966b5eb17fca0dbf6deb5f59bae3bfdd2a2`, artifact `Raphael-Installer-Candidate-UNVERIFIED-4.49.2`; its ZIP contains `Raphael-Setup-4.49.2.exe` and `SHA256.txt`. The successful run performed clean Windows unit tests, source audit, PyInstaller build, Defender scans of app and installer, Inno Setup compile, and artifact upload. A separate private PR test run passed.
- **Owner-PC checks:** owner reported local app and data backups, clear Defender scan, checksum match between the downloaded installer and its supplied `SHA256.txt`, and successful upgrade from the existing Raphael installation. Screenshots show installed v4.49.2, TikFinity ONLINE, Twitch CONNECTED with five active and enabled alert categories, optional channel-point rewards unavailable/off, healthy voice and visuals, and 17 built-in tests passed with 0 failures and 0 warnings including privacy boundary PASS. Owner subsequently confirmed follow-test speech and visual, full exit/restart, and retained connection/alert settings.
- Keep the owner's local backup. Rollback and uninstall were not exercised. A local synthetic alert does not prove a genuine live Twitch notification; that remains **UNVERIFIED**. Channel-point rewards are unavailable on this account and must not be claimed tested.

## Private-to-public artifact handoff fix (prepared; not executed)

- `.github/workflows/windows-publish-approved.yml` is modified on the private feature branch only. Its separate manual, main-only dispatch is pinned specifically to source run `36078532033`, original source SHA, branch, repository, workflow identity, successful conclusion, and first run attempt. The publisher no longer accepts a newly rebuilt `Raphael-Approval-Pending-*` candidate as an alternative for v4.49.2.
- After **separate owner approval of the exact installer and release notes**, the manual workflow requires the approved installer SHA-256, file size, release version and publication phrase. It downloads **only** `Raphael-Installer-Candidate-UNVERIFIED-4.49.2` from the pinned private run, checks exact file membership, file size, computed SHA-256 and its supplied checksum file, then generates release metadata from the downloaded EXE bytes without building or altering the application. Existing draft-first publisher verifies metadata again before publication.
- New fail-closed workflow contract tests first failed against the old handoff and passed after the change. This is not an end-to-end public publication test: the manual workflow cannot run from the unmerged feature branch, and no publication has been attempted.
- **Artifact expiry:** original Actions artifact has 3-day retention, with recorded expiry 2026-09-28 00:40:51 UTC. If it expires before separately approved publication, this exact-run workflow must stop. Do not substitute a different build or claim a new installer was owner-tested. Preserve the owner-downloaded original for a separately reviewed archival/re-upload path if needed.

## Remaining release gates

1. Owner separately reviews final v4.49.2 release notes and approves exact installer SHA-256/size and merge/public release. No merge, public release, updater publication, additional installation or tag is authorized by release preparation.
2. Before any manual publication, verify the source artifact still exists and the approved hash/size match the original installer. The previous main-only private candidate workflow stages the older `VERSION = "4.48.0"` baseline and would build different bytes; **do not use it to substitute** for the owner-tested v4.49.2 installer.
3. Genuine live Twitch event→speech+overlay remains unverified; document this clearly, with channel points unavailable on the owner account. No paid event or arranged follow is needed for the preparation stage.
4. No destructive rollback/uninstall test was performed. Keep the owner backup until the separate release decision and record that limitation.

## Draft release notes (not published)

**Raphael TTS v4.49.2 — Twitch integration**

Raphael can connect to Twitch alongside TikFinity through browser-assisted sign-in. The Twitch tab offers individual alerts for follows, subscriptions, gifted subscriptions, incoming raids and Cheers/Bits, with separate connection statuses and local test buttons. Twitch alerts use Raphael's existing speech and visual alert queue. Where supported, custom channel-point rewards require explicit selection; viewer-entered messages are not read. The owner-tested installer upgraded and restarted successfully with existing settings, and all 17 built-in diagnostics passed. Genuine live Twitch event delivery is not yet verified; channel-point rewards were unavailable on the owner's account. Install or update outside an active livestream. Preserve a backup while testing.

**Do not run publishing workflows or merge the private draft PR without the owner's separate explicit approval.**
