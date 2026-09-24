# Raphael Windows Installer and Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the working v4.47.1 folder-based launch with a tested per-user Windows installation and subsequently an opt-in, verified in-app update flow, without publishing private source.

**Architecture:** Reconstruct a clean, pinned Python build from audited v4.47.1 source in the private repository; package the Tk/SAPI/audio/tray application as a Windows `onedir` executable; distribute it through a conventional per-user Inno Setup installer. Only after a real Windows install/upgrade smoke test, add an in-process release checker and a narrowly scoped installer handoff using the public RaphaelAlert Releases endpoint. Public publication is an explicit, separate owner-approved action.

**Tech Stack:** Python 3.13 on Windows 11 x64; existing tkinter, pywin32/SAPI, sounddevice/WASAPI, numpy, Pillow, pystray, websocket-client; unittest; PyInstaller `onedir` (subject to integration proof); Inno Setup; GitHub Actions Windows runner; GitHub Releases HTTPS.

**Spec:** `docs/superpowers/specs/2026-09-24-raphael-installation-updates-design.md`

## Global Constraints

- Preserve working v4.47.1 gift/follow/moderator event handling, queue freshness, speech/audio, visual overlay, TikFinity connection and background-to-tray defaults. No unrelated refactor or additional AI/server process.
- Private repo `Cyberspectraa/RaphaelAlert-Source` stores reviewed source, tests, build tools and workflows; public `Cyberspectraa/RaphaelAlert` stores only explicitly approved, verified release artifacts and public metadata.
- Never upload the old `.venv`, the quarantined v4.47.2 installer or its custom extractor, logs, settings, credentials, tokens, user paths, or local audio captures.
- Install per user into `%LOCALAPPDATA%\Programs\Raphael`; preserve `%LOCALAPPDATA%\RaphaelTTS` during install, upgrade and default uninstall. Windows login autostart is off unless the user opts in.
- A live stream or running Raphael instance blocks installation until a clean shutdown; never silently install or overwrite a running executable.
- A SHA-256 value served beside an asset on the same compromised release account is not independent publisher authentication; never represent hashes or hosting as proof that malware cannot exist.
- The previously reported Defender `Trojan:Win32/Sabsik.FL.A!ml` detection is unresolved. Do not release an executable still detected or ask for a Defender exclusion. Actual Windows execution and updated security scanning are mandatory release gates.

## File Map and Existing-Source Facts

The current private repository begins with a README and approved spec, not application code. The source baseline for **Task 1 only** is the conversation's `Raphael-TTS-v4.47.1-background-EXE.zip`; its `Raphael/raphael/app.py` is the main ~6,100-line application, `Raphael/raphael/always_on.py` controls HKCU Run and tray, `Raphael/raphael/queue_freshness.py` owns expiry; existing tests are `Raphael/tests/test_background_exe.py` and `Raphael/tests/test_queue_freshness.py`. The ZIP's `Raphael/requirements.txt` uses unpinned lower bounds and its `.venv` is tied to the owner's Python installation. Preserve existing code, tests and assets only after source review; neither old binary nor environment is a source of trust.

Private repo target paths: `raphael/app.py` (existing application, narrowly modified); `raphael/always_on.py` (existing startup integration); `raphael/queue_freshness.py` and `raphael/visual_themes.py` (retain); `raphael/runtime_paths.py` (packaged vs source resource and user-state paths); `raphael/update_client.py` (version/asset validation and downloads); `config/settings.json` (non-personal default template only); `assets/raphael_notice.wav` (existing asset after review); `tests/` (existing tests and focused new tests); `tools/audit_source.py` (allowlist and secret checks); `packaging/Raphael.spec` (PyInstaller); `packaging/Raphael.iss` (Inno Setup); `scripts/build-windows.ps1`, `scripts/smoke-windows.ps1`, `scripts/make-release-manifest.ps1` (reproducible build and Windows verification); `.github/workflows/windows-build.yml` (private artifact build only); `.gitignore` and `requirements.lock` (source hygiene, reviewed/pinned dependencies). The update client is **not** another long-running process.

## Review Focus

1. **Python absent / different installation:** installed Raphael still launches via its packaged interpreter; Task 3 smoke-test on a clean Windows user profile without relying on an existing `python.exe`.
2. **Old auto-start entry:** a previously opted-in HKCU Run entry is repaired to the permanent installed `Raphael.exe`, but a previously disabled entry remains disabled; Tasks 2 and 4 test both.
3. **Interrupted update / active stream:** no installation starts while Raphael is busy; an aborted update leaves the previous installation usable and its settings intact; Tasks 4 and 6 test this.
4. **Malicious release metadata or corrupted asset:** wrong host, path, version, filename, size, hash, redirection origin, or malformed JSON is rejected; Task 5 pins each case.
5. **Missing stream-dependent hardware/software:** absent Elgato output, disconnected TikFinity or missing SAPI voice produces an actionable diagnostic instead of an unhandled startup crash; Task 3 Windows smoke test covers each.

---

## Phase A — independently useful installed app, no network updater

### Task 1: Import and audit the working v4.47.1 source

**Files:** Create/retain `raphael/{app.py,always_on.py,queue_freshness.py,visual_themes.py}`, `tests/{test_background_exe.py,test_queue_freshness.py}`, `assets/raphael_notice.wav`, `config/settings.json`, `requirements.txt`, `.gitignore`, `tools/audit_source.py`, `tests/test_source_audit.py`. Do not import the previous launcher EXE or its bundled virtual environment.

**Interfaces:** `tools.audit_source.check_tree(root: Path) -> list[str]` returns a list of specific violations; the build refuses to proceed if nonempty. Keep `RaphaelApp` and `main()` callable as in v4.47.1.

- [ ] **Step 1: Extract in a disposable local working directory and manually review candidate text and asset files.** Source is under ZIP prefix `Raphael/`. Inspect dependency imports, network URLs, installers, executable headers, and `config/settings.json` before staging. Document allowed files and package hashes privately; strip any user-specific defaults. Do not execute the old ZIP's `.exe` or its `.venv`.
- [ ] **Step 2: Write the failing audit test** in `tests/test_source_audit.py` using `unittest`: `with tempfile.TemporaryDirectory() as d: root=Path(d); (root/'.venv').mkdir(); self.assertTrue(check_tree(root))`; similarly create `logs/raphael.log`, `config/settings.json` with a sample secret key, and a normal `raphael/app.py`, asserting violations only for the first three.
- [ ] **Step 3: Run `py -3.13 -m unittest tests.test_source_audit -v` on Windows;** expect FAIL because `tools.audit_source.check_tree` does not exist.
- [ ] **Step 4: Add the minimal `check_tree` implementation**: scan relative paths and refuse `.venv/`, `logs/`, `data/`, `dist/`, `build/`, `*.exe`, `*.dll`, `*.pyd`, and `*.pyc` in staged source; for text settings and tracked text, reject key names `token`, `password`, `secret`, and `api_key` when paired with a nonempty value. This is an additional hygiene control, not a substitute for a manual audit. `.gitignore` must include those generated/local paths and `__pycache__/`.
- [ ] **Step 5: Run `py -3.13 -m unittest discover -s tests -v` and `py -3.13 tools/audit_source.py .`;** adjust only audit false positives verified against actual inputs; expect existing tests and new tests PASS, and an empty violation list for the staged source.
- [ ] **Step 6: Review exact dependency versions from the clean, reviewed Windows environment**, replace lower-bound `requirements.txt` with a pinned `requirements.lock` generated from that environment, check PyPI package provenance, and commit only reviewed source/assets/tests: `git add raphael tests assets config requirements.txt requirements.lock tools .gitignore && git commit -m "chore: import audited Raphael baseline"`. No user settings or binaries in git.

### Task 2: Fix installed paths, foreground/background entry and startup registration

**Files:** Create `raphael/runtime_paths.py`, `tests/test_runtime_paths.py`, `tests/test_startup_installed.py`; modify `raphael/app.py` at `BASE`, `LOG_DIR`, `main()` and existing startup-manager calls; modify `raphael/always_on.py` at `command_line()`, `status()`, `enable()` and `repair_if_needed()`.

**Interfaces:** `runtime_paths.resource_root() -> Path`; `runtime_paths.user_data_root() -> Path`; `always_on.WindowsStartupManager(base_dir: Path).command_line(delay_seconds: int=0) -> str`; existing `RaphaelApp(root, background_mode=True)` remains. `resource_root()` selects `Path(sys._MEIPASS)` when frozen and the repository root when running from source; `user_data_root()` retains `%LOCALAPPDATA%\RaphaelTTS` on Windows.

- [ ] **Step 1: Add failing tests** for frozen/source resource roots using `unittest.mock.patch.object(sys, '_MEIPASS', path, create=True)` and direct `resource_root()` calls; assert user data remains outside `Program Files`/the install dir. Add startup tests with a fake installed `Raphael.exe` and deliberately absent `.venv`: `status()` and `enable()` must accept the EXE; when no existing registry entry, `repair_if_needed()` must not enable autostart. Keep existing source-mode fallback tests.
- [ ] **Step 2: Run `py -3.13 -m unittest tests.test_runtime_paths tests.test_startup_installed -v`;** expect missing module and/or failure because current `WindowsStartupManager.enable()` requires `pythonw.exe` and `app.py`.
- [ ] **Step 3: Implement `resource_root()` and `user_data_root()`;** set `BASE=resource_root()`, `LOG_DIR=user_data_root()/ 'logs'`, preserving `CONFIG_PATH=user_data_root()/'settings.json'`. Ensure all directory creation and diagnostic output work in a per-user install and source run. Avoid modifying gift/event and audio internals.
- [ ] **Step 4: In `always_on.py`, use a helper `installed_exe() -> Path | None`** to choose EXE-first verification in `enable()`/`status()`/`repair_if_needed()`; retain the old `pythonw` path only for source installs. Preserve opt-in: `repair_if_needed()` returns False when no prior Run value/task. Keep `command_line()` quoted and add `--startup-delay 15` only to opted-in launch entries.
- [ ] **Step 5: Make packaged `Raphael.exe` start in tray mode by default** via a narrow frozen-mode predicate in `main()`, but allow explicit diagnostic/source execution; keep mutex `Local\\RaphaelTTS_SingleInstance_v1`, `Open Raphael`, and `Exit` through the existing tray. Unit-test duplicate-entry behaviour without spawning a second real stream worker.
- [ ] **Step 6: Run existing and new tests and compile source:** `py -3.13 -m unittest discover -s tests -v` then `py -3.13 -m compileall -q raphael`; commit `git add raphael tests && git commit -m "fix: package-safe paths and installed tray startup"`.

### Task 3: Create repeatable self-contained Windows build and real native smoke test

**Files:** Create `packaging/Raphael.spec`, `scripts/build-windows.ps1`, `scripts/smoke-windows.ps1`, `tests/test_packaging_layout.py`; modify `requirements.lock` only after reviewing any necessary hidden imports.

**Interfaces:** `scripts/build-windows.ps1` exits nonzero on any build/test/audit error and outputs `dist/Raphael/Raphael.exe` plus runtime contents. `scripts/smoke-windows.ps1 -AppPath dist/Raphael/Raphael.exe` records PASS/FAIL per native integration, without silently bypassing security software.

- [ ] **Step 1: Write a failing packaging-layout test** asserting `packaging/Raphael.spec` selects `EXE(..., console=False)` and `COLLECT(...)`, includes `assets/` and `config/`, and does not include `.venv` or the old launcher; verify the build script invokes `tools/audit_source.py` and `unittest discover` before PyInstaller. Run `py -3.13 -m unittest tests.test_packaging_layout -v` and see missing/build-file failures.
- [ ] **Step 2: Create a normal PyInstaller `onedir` spec** with `raphael/app.py` as entry, `pathex=['raphael']`, `datas=[('assets','assets'),('config','config')]`, and only reviewed hidden imports required by `win32com.client`, `pythoncom`, `pywintypes`, Tk, sounddevice and pystray. Do not use `onefile`, UPX, custom bootstrap extractors, or post-build binary patching. Confirm the actual bundle tree before finalising spec options.
- [ ] **Step 3: Implement `build-windows.ps1` with fail-fast commands**: `py -3.13 -m venv .buildvenv`, `.buildvenv\\Scripts\\python.exe -m pip install --require-hashes -r requirements.lock` once a reviewed hash lock exists (otherwise fail rather than silently resolving floating deps); run audit/tests; install an explicitly pinned PyInstaller build dependency; run `.buildvenv\\Scripts\\pyinstaller.exe --noconfirm packaging\\Raphael.spec`; assert `dist\\Raphael\\Raphael.exe` exists. Exclude `.buildvenv/` from git and packaging.
- [ ] **Step 4: Run the build on Windows 11 x64,** record dependency and PyInstaller versions, and examine PyInstaller warnings and actual folder sizes; stop and correct missing hooks based on actual errors, never assume the ZIP's original `.venv` works in the build. Run `Get-AuthenticodeSignature` and a current Defender scan of executable and DLL tree; if detected, halt and investigate rather than publishing.
- [ ] **Step 5: Implement and run `smoke-windows.ps1`** on a clean Windows user environment that does not rely on a pre-existing Python installation: assert EXE runs to tray with no console; second launch does not duplicate process; tray Open/Exit work; report whether SAPI voice, saved WASAPI selection (and missing-device diagnostic), TikFinity connected/disconnected states, animations, and settings saving work. Test the missing-voice case as a reported diagnostic; simulate event speech via TEST ALL without a real livestream, then separately verify with a real stream when available. Record the actual owner-run results; failure blocks Task 4 release qualification.
- [ ] **Step 6: Re-run unit tests and security checks,** commit only specs/scripts/tests/lock and fixes: `git add packaging scripts tests requirements.lock raphael && git commit -m "build: produce self-contained Windows onedir app"`. Preserve the prior working v4.47.1 folder for rollback.

### Task 4: Package and test the conventional per-user installer (Phase A release gate)

**Files:** Create `packaging/Raphael.iss`, `tests/test_installer_contract.py`; update `scripts/build-windows.ps1` to run Inno Setup only after Task 3 build/test/scanner checks; extend `scripts/smoke-windows.ps1` for install/upgrade/uninstall.

**Interfaces:** Inno Setup consumes `dist/Raphael/**` and writes `release/Raphael-Setup-<version>.exe`; its AppId and install path stay identical across versions. No network updater is bundled in Phase A.

- [ ] **Step 1: Write failing `test_installer_contract.py`** reading the `.iss` text and asserting `PrivilegesRequired=lowest`, a fixed GUID AppId, `%LOCALAPPDATA%`-equivalent `DefaultDirName={localappdata}\\Programs\\Raphael`, `Uninstallable=yes`, correct `Raphael.exe` shortcut targets, and **no** uninstall/delete rule targeting `{localappdata}\\RaphaelTTS`; assert installer contains no custom ZIP-extraction command and no RunAtStartup registry entry.
- [ ] **Step 2: Run `py -3.13 -m unittest tests.test_installer_contract -v`;** expect missing installer definition.
- [ ] **Step 3: Add `Raphael.iss`** with `AppName=Raphael TTS`, stable AppId, version read from one checked build version source, `DefaultGroupName=Raphael`, `PrivilegesRequired=lowest`, `{#...}` paths grounded in `dist/Raphael`, standard uninstaller, optional desktop icon and launch-after-install unchecked by default. The installer must check whether Raphael is running and refuse/postpone replacement rather than forcibly terminating it.
- [ ] **Step 4: Run Inno Setup's `ISCC.exe` on Windows** to produce a standard per-user installer; capture return code, inspect the installed file list, update `%LOCALAPPDATA%\\Programs\\Raphael` rather than a versioned new directory, and scan extracted package + installer with current Defender. If any detection is reported, halt and investigate the exact file; do not add exclusions or publish.
- [ ] **Step 5: Run user-machine acceptance checks with a preserved backup:** fresh install -> launch from Start menu -> tray Open/Exit -> TEST ALL -> opt-in auto-start and opt-out -> modify settings -> install a second test version while stopped -> confirm settings unchanged and one Installed Apps entry -> uninstall -> confirm settings still present -> reinstall/rollback using the older verified installer. Attempt upgrade while Raphael is running and while active stream is indicated: installation must postpone, never interrupt speech or live events. Record failures as blockers.
- [ ] **Step 6: Commit after a verified Windows install and source tests:** `git add packaging scripts tests && git commit -m "build: add tested per-user Raphael installer"`. Stop here for an owner-accepted **installable** milestone before enabling network-based updates. Do not publish Phase A to the public repository without explicit release approval.

## Phase B — secure user-approved in-app updates (requires Phase A accepted)

### Task 5: Implement strict version and release-asset validation

**Files:** Create `raphael/update_client.py`, `tests/test_update_client.py`, `scripts/make-release-manifest.ps1`; modify `requirements.lock` only if an additional reviewed dependency is truly required.

**Interfaces:** `parse_version(text: str) -> tuple[int,int,int]`; `validate_release(payload: dict, current: str) -> dict | None` returns immutable validated fields `{version, notes, url, filename, sha256, size}` or None when not newer; `verify_download(path: Path, sha256: str, size: int) -> bool` reads a streamed hash. An invalid payload raises `ValueError` and must never return an executable command.

- [ ] **Step 1: Write failing table-driven tests** for `parse_version`: accept `4.47.1` and `v4.47.2`, reject `4.47`, negative/mixed text, leading/trailing shell characters, and pre-releases unless explicitly supported. Write release tests for older/equal version returning None; wrong owner/repo, unexpected asset count/name, asset hostname, malformed version, missing/invalid 64-char hex checksum, unreasonable size, malformed note fields, and non-HTTPS URL raising `ValueError`. Write hash tests with known bytes for correct and incorrect size/digest, including a truncated file.
- [ ] **Step 2: Run `py -3.13 -m unittest tests.test_update_client -v`;** verify failures because client/functions do not exist.
- [ ] **Step 3: Implement the validators with standard-library `re`, `urllib.parse`, `hashlib`, and `pathlib`,** enforcing a fixed public GitHub repository and exact expected installer filename pattern; accept only HTTPS URLs from a documented allowlist of GitHub release asset download domains/paths and refuse redirect to an unapproved destination. Treat the release manifest checksum as corruption detection, not independent authenticity. Keep limits on maximum downloaded size and metadata length.
- [ ] **Step 4: Implement `make-release-manifest.ps1`** to derive the installer SHA-256 and file size from the completed, scanned artifact; include exact release version, filename and immutable asset URL after release publication. Use a reviewed public manifest schema, and test it against the validator; refuse mismatched version/file/hash values.
- [ ] **Step 5: Run `py -3.13 -m unittest discover -s tests -v`;** confirm malformed and hostile metadata are rejected, while one valid newer version is accepted. Commit `git add raphael/update_client.py tests/test_update_client.py scripts/make-release-manifest.ps1 && git commit -m "feat: validate Raphael release metadata and downloads"`.

### Task 6: Wire update UI, idle-only install handoff and recovery

**Files:** Modify `raphael/app.py` and existing tray control integration in `raphael/always_on.py` only as needed; modify `raphael/update_client.py`; create `tests/test_update_flow.py`; update `scripts/smoke-windows.ps1` with update acceptance cases.

**Interfaces:** `check_for_update(current: str) -> dict | None` fetches the allowlisted release metadata with a short timeout and no automatic installer execution; `download_verified(release: dict, target_dir: Path) -> Path` writes a temp `.part` file and atomically renames only after validation; `RaphaelApp.request_update()` provides a user-approved, stream-idle installer handoff through the existing `quit_app()` path.

- [ ] **Step 1: Write failing flow tests** with a fake HTTP transport and fake stream state: no update when equal/older; available newer version shows version and notes but does not download automatically; wrong hash leaves no executable target; an active stream, non-idle queue or speech prevents installation; user cancellation does not call `quit_app`; install-approved idle state triggers graceful quit and exactly one validated installer launch. Test file write failure and shutdown failure leave previous app and settings unchanged.
- [ ] **Step 2: Run `py -3.13 -m unittest tests.test_update_flow -v`;** expect missing UI/client behaviour rather than incidental network errors.
- [ ] **Step 3: Implement a non-resident check action** (manual Check for Updates in existing controls/tray, optionally a lightweight once-per-session check) using HTTPS with explicit timeouts; show only release version, notes, current version and Install/Cancel. Catch offline/timeout errors and show a nonblocking status; never start a new server or poll continuously.
- [ ] **Step 4: Implement the bounded download/installer handoff**: refuse installation if a livestream is active, speech or queue is non-idle, or Raphael cannot confirm safe shutdown; download to `%LOCALAPPDATA%\\RaphaelTTS\\updates` as `.part`, reject bad size/hash, and only then stage a fixed local installer command. Use an external standard installer process after the app closes; never overwrite `Raphael.exe` from inside its own process or execute a URL/command obtained unvalidated from metadata. Keep a safe manual recovery path if installer exits unsuccessfully.
- [ ] **Step 5: Run the full source test suite and owner Windows update smoke test**: no-update path; offline path; opt-in download; canceled update; wrong-hash rejection; attempt while streaming; successful idle update; restart to tray; existing settings/audio/overlay preserved; interrupted installer and rollback via previously verified installer. Record outcome before enabling public release.
- [ ] **Step 6: Commit `git add raphael tests scripts && git commit -m "feat: add opt-in verified idle-only Raphael updates"`. Do not auto-install updates at login, during a stream, or while speech is active.

### Task 7: Add controlled private build workflow and public release approval boundary

**Files:** Create `.github/workflows/windows-build.yml`, `docs/RELEASE.md`, `tests/test_release_policy.py`; update `README.md` in private repo with build commands only. The public repo gets no file until user specifically approves a verified release.

**Interfaces:** A Windows CI run uploads a **private Actions artifact** containing installer, checksums, build version and test report. No workflow has authority to publish directly to `Cyberspectraa/RaphaelAlert` in this phase.

- [ ] **Step 1: Write failing policy tests** that parse the workflow and assert it runs `scripts/build-windows.ps1`, scopes `permissions: contents: read`, uploads to private Actions artifacts, does **not** use a long-lived PAT or a public-repo release action, and does not upload `requirements.lock`'s local environment, `.venv`, user settings or full source as a release asset.
- [ ] **Step 2: Run `py -3.13 -m unittest tests.test_release_policy -v`;** expect missing workflow or assertions to fail.
- [ ] **Step 3: Create the private Windows workflow** with `workflow_dispatch`, a pinned Windows runner/toolchain, Python 3.13, pinned build dependencies, audit, tests, PyInstaller build, Inno Setup build, and private artifact upload; fail closed on test/build/scan warnings requiring security investigation. Document the exact artifact and logs to inspect. Avoid using the public GitHub repository to compile or store source.
- [ ] **Step 4: Trigger workflow manually from the private repo and inspect the full build and scanner output,** then run the actual installer on the owner's Windows 11 machine. Do not mistake an Actions success badge for proof that SAPI, audio routing, tray, and real TikFinity traffic work locally.
- [ ] **Step 5: Present a release candidate report** with version, commit SHA, scanned file hashes, Windows smoke-test results, outstanding detections and an explicit approval request. Only after approval, publish the reviewed installer, notes and checksum/manifest to public RaphaelAlert Releases, preserving private source boundaries.
- [ ] **Step 6: Run `py -3.13 -m unittest discover -s tests -v` and `git status --short`,** commit workflow and release docs: `git add .github docs README.md tests && git commit -m "ci: build privately and gate public Raphael releases"`.

## Required final evidence

Do not claim the installer or updater works just because tests or archive inspection pass. Report separately: source tests, Windows build, executable/tray/TTS/WASAPI/TikFinity smoke tests, installer upgrade/uninstall, updater cancellation and rollback, malware scan outcomes, and owner-approved public publication. If Windows execution or security verification cannot be performed, hand off the exact candidate and smoke-test instructions, explicitly label the release **unverified**, and keep it off the public release channel.
