# Raphael Automatic Release and Download Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a manually approved, automated public installer release pipeline and make Raphael's on-demand update check download a newer verified installer automatically, leaving installation behind an explicit Install update button.

**Architecture:** Keep private-source candidate builds separate from a manually dispatched, environment-approved release workflow. Reuse the current bounded GitHub release client and atomic download service; add a small pure updater state/controller and a tested installer handoff in the Tk launcher. The public repository receives only the single installer asset and public metadata after all release gates pass.

**Tech Stack:** Python 3.13, tkinter, unittest, PyInstaller onedir, PowerShell 7/GitHub Actions Windows 2022, Inno Setup 6, Microsoft Defender, GitHub Releases REST API.

**Spec:** `docs/superpowers/specs/2026-09-24-raphael-automatic-release-and-download-design.md`

## Global Constraints

- Keep `Cyberspectraa/RaphaelAlert-Source` private; publish only the installer and release information in public `Cyberspectraa/RaphaelAlert`.
- Do not add a resident update service, background poller, extra AI server or user-side project ZIP. Checks occur only after clicking Check for updates.
- Do not interrupt streaming, kill Raphael, force Windows Security exceptions, silently install, auto-publish on merge, or auto-start an installer.
- The owner must approve each public release using a protected GitHub Actions environment; public-repository Contents read/write credentials are available only to its approved publish job.
- Stable release `vX.Y.Z` has exactly one binary asset `Raphael-Setup-X.Y.Z.exe` and a release-note line `Installer SHA-256: <64 lowercase hex characters>`; calculate size/digest from the final installer bytes.
- Preserve existing Inno Setup app ID, per-user install path, running-instance guard, settings directory, existing voice/TikFinity/overlay/tray functions and current working installer.
- Never treat a same-account SHA-256 as independent publisher authentication; stop on scanner detection and do not bypass Windows warnings.

## File responsibilities

- `raphael/update_client.py`: stable-release schema and version validation (modify only if stricter validation is needed).
- `raphael/update_service.py`: HTTPS metadata fetch, bounded verified download, persistent cache verification and cancellation.
- `raphael/update_flow.py` (new): pure UI-independent update state transitions; only exposes verified installer as ready.
- `raphael/launcher.py`: Tk buttons, main-thread UI updates and user-confirmed installer handoff.
- `raphael/install_handoff.py` (new): reverify exact cached installer and defer launch until Raphael fully exits, without shells or untrusted paths.
- `scripts/release_metadata.py` (new): pure local release metadata/notes builder from exact installer; stable-version ordering.
- `scripts/publish_release.py` (new): minimal GitHub API draft/upload/verify/publish client with injectable HTTP for tests.
- `.github/workflows/windows-public-release.yml` (new): manual, protected approval, build/audit/test/scan, public publish on success only.
- `.github/workflows/windows-installer-candidate.yml`: retain private and nonpublishing; extend version staging only if necessary for a matching tested candidate.
- Tests in `tests/test_update_flow.py`, `tests/test_update_service.py`, `tests/test_install_handoff.py`, `tests/test_release_metadata.py`, `tests/test_publish_release.py`, `tests/test_public_release_ci.py`.

## Review Focus

- Cached EXE changed after initial download: rehash before ready state and before any installer launch; test tampering in Tasks 2 and 4.
- GitHub transient failure or cancelled/incomplete download: remove `.part`, leave Raphael usable and never expose Install update; test in Task 2.
- Rapid double-clicks/overlapping update checks: only one worker, no duplicate downloads or duplicate installer launch; test in Tasks 3 and 4.
- Existing stable tag, older requested version, partial upload or API failure: do not overwrite/publish and leave a draft if applicable; test Tasks 5 and 6.
- Stream status unknown, active stream, user cancels Windows installer, or process-exit race: do not force-stop or replace running files; test Task 4 plus owner Windows acceptance in Task 8.

---

### Task 1: Confirm baseline and protect the release boundary

**Files:** Modify `tests/test_installer_candidate_ci.py`; create `tests/test_public_release_ci.py`; read `raphael/launcher.py`, `raphael/update_service.py`, `.github/workflows/windows-installer-candidate.yml`, `packaging/Raphael.iss` and `scripts/build-windows.ps1` before changes.

**Interfaces:** Consumes existing `fetch_latest(installed_version) -> Release | None`, `download_verified(release, updates_dir) -> Path`, `app.VERSION`, and the candidate workflow. Produces automated policy assertions guarding public workflow triggers/permissions and preserving existing candidate isolation.

- [ ] **Step 1: Capture the known-good baseline:** on a private feature branch, run `py -3.13 -m unittest discover -s tests -v` on Windows (or `python3 -m unittest discover -s tests -v` for cross-platform tests). Record existing failures; do not touch the installed v4.49.0 or publish.
- [ ] **Step 2: Add failing policy tests:** add to `tests/test_public_release_ci.py` a unittest reading the new workflow file as text and asserting manual `workflow_dispatch`, a protected `environment`, `contents: read` for the build job, no `pull_request:`/`push:`/`schedule:`, and no release-publication step in the candidate workflow. Check exact job permissions and scopes rather than substring-only checks where YAML structure matters.
- [ ] **Step 3: Run** `py -3.13 -m unittest tests.test_public_release_ci -v`; expect failure because the release workflow does not exist. Do not create a dummy publishing workflow merely to pass the test; Task 7 adds the real workflow.
- [ ] **Step 4: Commit baseline tests** with `git add tests/test_public_release_ci.py tests/test_installer_candidate_ci.py && git commit -m "test: pin private and public release boundaries"` once the tests correctly describe the intended workflow (their red state is expected until Task 7).

### Task 2: Verified downloads and safe reuse

**Files:** Modify `raphael/update_service.py`, `tests/test_update_service.py`; optionally add a tiny verified-cache helper inside `update_service.py` rather than duplicate hashing logic.

**Interfaces:** Retain `download_verified(release: Release, updates_dir: Path) -> Path`; add `verify_cached(release: Release, path: Path) -> bool` and optionally `download_verified(release, updates_dir, cancel: Callable[[], bool] | None = None) -> Path` without breaking existing callers. Cache is never trusted solely by filename.

- [ ] **Step 1: Add failing tests** for a correct preexisting cache (avoid network), modified cache (redownload or reject), truncated/oversized download, malicious redirects, interrupted download, cancellation mid-stream and `*.part` cleanup. Build `Release(version='4.49.1', name='Raphael-Setup-4.49.1.exe', url='https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.49.1/Raphael-Setup-4.49.1.exe', size=len(content), sha256=hashlib.sha256(content).hexdigest())`; mock the existing opener to feed deterministic byte chunks. Assert failed paths never leave a final `.exe`.
- [ ] **Step 2: Run** `py -3.13 -m unittest tests.test_update_service -v`; verify new cases fail for missing cache/recheck or cancellation behavior.
- [ ] **Step 3: Implement** `verify_cached` by calling existing `_check_release`, requiring `path.resolve() == (updates_dir.resolve() / release.name)` at the caller boundary, checking `is_file()`, exact `stat().st_size` and streamed SHA-256. Refuse symlink or unexpected filename/path. For `download_verified`, verify existing target before reusing; otherwise stream to a unique `.part` using the existing bounded allowlist, hash and `os.replace` only on success. Check optional cancellation inside the chunk loop; cleanup partial on every exception; do not let cache validation errors expose a ready installer.
- [ ] **Step 4: Run** `py -3.13 -m unittest tests.test_update_service tests.test_update_client -v`; expect all PASS, then `git add raphael/update_service.py tests/test_update_service.py && git commit -m "feat: revalidate cached installer and cancellable verified download"`.

### Task 3: On-demand update flow and Tk controls

**Files:** Create `raphael/update_flow.py`, `tests/test_update_flow.py`; modify `raphael/launcher.py`, `tests/test_update_launcher.py`.

**Interfaces:** `UpdateFlow` tracks states `idle`, `checking`, `downloading`, `ready`, `error`; `begin() -> bool` returns false while busy; `set_ready(release: Release, path: Path)`, `fail(message: str)`, `reset()` never create ready state before successful verification. `launcher.check_for_updates()` starts one worker; `launcher.install_update()` initiates Task 4's handoff.

- [ ] **Step 1: Write failing pure-state tests**: a missing/no-newer release resets to idle, found newer release starts download without an intermediate Yes/No, completed verified download alone exposes ready state, failure/cancel resets and removes install availability, repeated clicks while checking/downloading return false, and repeated click in ready state revalidates cached installer.
- [ ] **Step 2: Run** `py -3.13 -m unittest tests.test_update_flow tests.test_update_launcher -v` and confirm the new cases fail.
- [ ] **Step 3: Implement** the small state controller and change `UpdatableRaphaelApp`: keep one Check for updates button and add an initially hidden/disabled Install update button; run fetch/download off-thread, marshal all label/button/messagebox changes with existing `_on_ui`; replace `_show_release()`'s askyesno download prompt with immediate verified download and an on-screen busy/progress indication. Keep no-newer/error/cancel results clear. Only set `_ready_release`/`_ready_path` after `download_verified` succeeded and `verify_cached` accepts the exact file. Provide a Cancel download action if network blocking can be interrupted safely; otherwise clearly label Cancel as stopping after the next chunk.
- [ ] **Step 4: Run** `py -3.13 -m unittest tests.test_update_flow tests.test_update_launcher tests.test_update_service -v`; expect PASS. Inspect Tk placement with a Windows candidate smoke test before release; do not change `raphael/app.py` speech and event engine as part of UI work.
- [ ] **Step 5: Commit** `git add raphael/update_flow.py raphael/launcher.py tests/test_update_flow.py tests/test_update_launcher.py && git commit -m "feat: download on update check and show opt-in install button"`.

### Task 4: Safe installer handoff, streaming protection and recheck

**Files:** Create `raphael/install_handoff.py`, `tests/test_install_handoff.py`; modify `raphael/launcher.py` and `tests/test_update_launcher.py`.

**Interfaces:** `prepare_install(release: Release, path: Path, updates_dir: Path, is_stream_active: bool | None) -> Path` verifies approved file and returns canonical path or raises `UpdateRejected`; `launch_installer(path: Path) -> None` starts only this approved EXE via direct Windows process launch, never shell text. The caller must obtain a real stream-active signal from existing app runtime, otherwise `None` requires explicit manual confirmation.

- [ ] **Step 1: Read** `raphael/app.py`'s actual stream/queue/shutdown hooks and `packaging/Raphael.iss`'s `AppMutex`/`CloseApplications` settings. Do not infer streaming status from TikFinity's ONLINE label. Decide whether to present the installer and let Inno Setup request an exit, or schedule a one-shot handoff after the existing normal tray Exit completes; document and choose the simplest race-safe path demonstrated on Windows.
- [ ] **Step 2: Add failing tests** for active stream (block), unknown stream (explicit confirmation required), queued speech, cancel confirmation, modified cached EXE just before launch (block), outside-cache path/symlink (block), repeated Install button presses (one launch), cancelled installer (settings and current app unchanged) and Windows start failure (helpful error, no forced exit).
- [ ] **Step 3: Run** `py -3.13 -m unittest tests.test_install_handoff tests.test_update_launcher -v`; expect FAIL on new behavior.
- [ ] **Step 4: Implement** final `verify_cached` call and exact path validation immediately before launch; show version and explicit Install confirmation with finish-streaming warning; use direct `subprocess.Popen([str(validated_path)], shell=False, close_fds=True)` only on Windows (or `os.startfile` only on already-revalidated exact path). Do not execute GitHub-provided commands, download URLs or filenames. Never kill Raphael; either let Inno Setup's already-tested running-instance guard ask the user to close Raphael, or use a validated one-shot exit handoff if Windows tests prove its timing. Disable Install while a handoff is pending.
- [ ] **Step 5: Run** all update/handoff tests and Windows manual cancel/exit checks; `git add raphael/install_handoff.py raphael/launcher.py tests/test_install_handoff.py tests/test_update_launcher.py && git commit -m "feat: confirm and reverify installer handoff"`.

### Task 5: Local release metadata generation and monotonic version gate

**Files:** Create `scripts/release_metadata.py`, `tests/test_release_metadata.py`.

**Interfaces:** `parse_version(value: str) -> tuple[int, int, int]` accepts only `X.Y.Z`; `build_release(version: str, installer: Path, latest_version: str | None, provenance: dict[str,str]) -> dict` yields `tag`, `asset_name`, `size`, `sha256`, `body` and rejects non-increasing versions, mismatched filename, wrong EXE, malformed provenance and missing file. Release `body` includes exactly one lower-case SHA-256 line.

- [ ] **Step 1: Write failing unittest** using `tempfile.TemporaryDirectory()`, an EXE-named fixture containing fixed bytes and `hashlib.sha256` to assert exact final byte size/digest and a single `Installer SHA-256: ...` line. Assert versions `4.49.1` > `4.49.0`, same/older blocked, malformed version blocked, wrong file blocked, notes don't contain private source/logs/paths, and no pre-release flag.
- [ ] **Step 2: Run** `py -3.13 -m unittest tests.test_release_metadata -v`; expect import failure.
- [ ] **Step 3: Implement** pure metadata builder streaming real installer bytes from disk; use narrowly formatted public provenance (public-facing build run URL, date, test/scan status without private runner paths or secrets). Print only safe fields to logs; provide a JSON output consumed by Task 6.
- [ ] **Step 4: Run** the metadata test module, then `git add scripts/release_metadata.py tests/test_release_metadata.py && git commit -m "feat: derive release notes and checksum from final installer"`.

### Task 6: Draft-first GitHub release publisher with mocked API tests

**Files:** Create `scripts/publish_release.py`, `tests/test_publish_release.py`.

**Interfaces:** `publish_release(metadata: dict, installer: Path, api: GitHubReleaseAPI) -> str` returns the published public release URL only after a verified upload. `GitHubReleaseAPI` uses a credential from process environment at run time; test suite injects a fake API (never real credentials).

- [ ] **Step 1: Write failing tests** for existing tag/release (no writes), creation of draft stable `vX.Y.Z`, exactly one EXE upload, returned asset name/size verification, upload failure (draft stays unpublished), size mismatch (draft stays unpublished), API rate limiting/permission failure (no published release), and successful publish only after asset verification. Test responses with fake API records; never call live GitHub in unit tests.
- [ ] **Step 2: Run** `py -3.13 -m unittest tests.test_publish_release -v`; expect FAIL on new publisher.
- [ ] **Step 3: Implement** minimal HTTP API adapter for `GET /repos/Cyberspectraa/RaphaelAlert/releases`, `GET /git/ref/tags/vX.Y.Z` (or equivalent collision validation), `POST /releases` with `draft=true, prerelease=false`, binary upload only to the trusted `uploads.github.com` release URL, asset readback and final `PATCH /releases/{id}` with `draft=false`. Require environment token and fixed owner/repo, reject redirects off approved GitHub hosts; do not log token, response authorization headers, local paths, private logs or source. On failure, preserve draft for diagnosis and exit nonzero. Validate `metadata['size']` and digest against installer again before upload.
- [ ] **Step 4: Run** publisher and metadata tests. Commit `git add scripts/publish_release.py tests/test_publish_release.py && git commit -m "feat: draft, verify and publish single-asset releases"`.

### Task 7: Protected manual release workflow; candidate remains private

**Files:** Create `.github/workflows/windows-public-release.yml`; modify `tests/test_public_release_ci.py` and, only if necessary for version support, `.github/workflows/windows-installer-candidate.yml`.

**Interfaces:** `workflow_dispatch` takes `release_version` (strict semver); protected environment `raphael-public-release` has reviewer approval, and its scoped `RAPHAEL_PUBLIC_RELEASE_TOKEN` is available only after every build/audit/test/scan gate succeeds. Tasks 5-6 form metadata and publication steps.

- [ ] **Step 1: Add failing workflow tests** to parse workflow YAML or inspect its effective keys: manual dispatch only; protected approval; branch pinned to protected `main`; version read as data, not interpolated into arbitrary shell; build job Contents read; publish job alone reads `RAPHAEL_PUBLIC_RELEASE_TOKEN`; no artifact ZIP/source/log upload to public; tests/source audit/plaintext-source check/Defender scans required before publisher; stable version and existing-tag checks enforced.
- [ ] **Step 2: Run** `py -3.13 -m unittest tests.test_public_release_ci tests.test_installer_candidate_ci -v`; expect the new release policy cases to fail.
- [ ] **Step 3: Implement** manual workflow: checkout pinned main commit; set Python 3.13; strict validated version staging (replace precisely one known `VERSION = "4.48.0"` baseline occurrence in runner only until source adopts a dedicated version input); call `scripts/build-windows.ps1`; scan unpacked app; compile `packaging/Raphael.iss`; scan installer and fail if Defender signature update/scan fails; compute final file digest, size and notes; publish using a separate protected job with an approved environment, narrow token, exact artifact ID and checksum revalidation. Avoid running PR-supplied scripts with privileged publisher secret; either keep the same protected main-run context and use environment approval after gates, or use a protected, reviewed publisher workflow artifact handoff with SHA pinning. Require branch protection and environment rules to be configured by owner before a live release.
- [ ] **Step 4: Run** `py -3.13 -m unittest discover -s tests -v` and `python tools/audit_source.py .`; inspect workflow permissions and manual trigger against Task 1 tests. Commit `git add .github/workflows/windows-public-release.yml tests/test_public_release_ci.py && git commit -m "ci: manually publish approved scanned installers only"`.

### Task 8: Windows acceptance, first live release and rollback rehearsal

**Files:** Modify `README.md` with public/private release boundary and exact owner setup/acceptance steps; no new application code unless a failing acceptance test reveals a bug.

**Interfaces:** Consumes a private Windows installer candidate for the updated app, an approved public-repo Contents read/write credential scoped only to `RaphaelAlert`, and environment approval. Produces a verified published stable release with one matching asset, or a documented failed gate without public release.

- [ ] **Step 1: Owner configures** private-repository GitHub environment `raphael-public-release` with required reviewer and an environment secret `RAPHAEL_PUBLIC_RELEASE_TOKEN` scoped to the public repo only; verify candidate workflow has no reference to that secret. Do not paste tokens into chat, documentation, code or logs.
- [ ] **Step 2: First inspect** `https://api.github.com/repos/Cyberspectraa/RaphaelAlert/releases/latest` and any existing `v4.49.0` tag. If baseline is absent, publish the EXACT already-owner-tested revised v4.49.0 EXE with its existing verified digest through a controlled approved baseline process; never rebuild different bytes under the same tag or overwrite any existing release. Check public metadata before proceeding.
- [ ] **Step 3: Build next-version private candidate** from feature branch with the updater, run all tests and Windows source audit, build/sign if available, Defender-scan unpacked app and EXE, then install on owner PC over v4.49.0 outside livestreaming. Confirm tray, settings, TEST ALL, SAPI voice, overlay, selected output and TikFinity; test a cancelled installer and a running-app warning.
- [ ] **Step 4: Trigger manual public release** of the approved exact candidate/version from protected main only after owner acceptance. Verify public `releases/latest` returns stable tag, exactly one `Raphael-Setup-X.Y.Z.exe`, correct asset byte size and digest matching final local EXE and one checksum line. Do not treat CI green or a draft as a published release.
- [ ] **Step 5: End-to-end test** from a safely retained older installed version: click Check for updates, observe automatic verified download and Install update button, cancel installation once, then confirm outside livestreaming and complete in-place upgrade. Test tampered downloaded file blocks installation, active-stream guard, running-app guard, settings survival, rollback with saved previous installer and no extra resident processes. Record Windows Security results without bypassing detections.
- [ ] **Step 6: Run final tests** `py -3.13 -m unittest discover -s tests -v` on Windows and review workflow/release logs for leaked paths or credentials; commit documentation with `git add README.md && git commit -m "docs: document approved release and update acceptance"` and retain a known-good installer. Mark release functioning only when public feed and owner Windows update flow both pass.

## Plan self-review

Coverage: private/public separation (Tasks 1, 6-8), automated approved publication (5-8), on-demand automatic verified download (2-3), opt-in install with stream and process safeguards (4, 8), error/cancel/cache cases (2-4), first baseline and real end-to-end update (8). Task 7 is deliberately blocked until owner configures the protected environment and narrowly scoped public-release credential. No ordinary merge or candidate run publishes anything. This document is a plan, not a claim that the feature or release is already working.
