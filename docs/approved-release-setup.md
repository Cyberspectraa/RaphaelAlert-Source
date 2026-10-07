# Raphael guarded release process

Raphael keeps application source private and publishes only the approved Windows installer to `Cyberspectraa/RaphaelAlert`.

Building and publishing are intentionally separate. A successful PR, merge or Windows build never publishes a public release by itself.

## One-time GitHub credential

The private source repository uses the Actions secret `RAPHAEL_PUBLIC_RELEASE_TOKEN` only in the manual publisher workflow.

That credential must be limited to the public `Cyberspectraa/RaphaelAlert` repository with only the permissions required to create releases and upload release assets. Do not place it in source, workflow inputs, logs, issues or chat.

## 1. Prepare the source

1. Work on a feature or maintenance branch.
2. Let the private unit tests and Windows candidate workflow pass.
3. Review the changes.
4. Merge the approved branch into private `main`.
5. Do not change `main` again between the final release-candidate build and publication. The publisher deliberately rejects a candidate from an older commit.

## 2. Build the exact private release candidate

Open **Actions → Raphael private release candidate (no publication) → Run workflow**.

Use:

- branch: `main`
- `release_version`: the semantic version already committed in the app and installer, such as `4.51.0`

The workflow:

- validates the committed app and installer versions without rewriting source;
- builds the application in a clean Windows environment;
- runs the unit tests and source audit;
- scans the unpacked application with Windows Defender;
- compiles the conventional Inno Setup installer;
- scans the installer;
- generates `SHA256.txt` and `release.json`;
- uploads `Raphael-Approval-Pending-X.Y.Z` privately.

Nothing is published by this workflow.

## 3. Test and approve the exact installer

Download the private approval artifact and test that exact installer on Windows.

At minimum verify:

- install or upgrade completes correctly;
- existing settings remain intact;
- Raphael launches normally;
- personas, voice selection, audio routing and visuals behave normally;
- Twitch/TikFinity controls still load as expected;
- **Check for updates** remains functional;
- Windows Security reports no unexpected detection.

Record:

- the successful candidate **run ID**;
- installer **SHA-256**;
- installer **size in bytes**.

If `main` changes after this candidate is built, build and approve a new candidate. Do not weaken this check.

## 4. Publish only the approved candidate

Open **Actions → Publish owner-approved Raphael candidate → Run workflow** on `main`.

Enter:

- `source_run_id`: the exact approved candidate run ID;
- `release_version`: the approved version;
- `approved_sha256`: the exact 64-character installer SHA-256;
- `approved_size`: the exact installer size in bytes;
- `approval_phrase`: `PUBLISH V<version> EXACT INSTALLER`.

The publisher verifies the candidate workflow identity, successful status, current `main` commit, repository ownership, artifact contents, filename, byte count, SHA-256, checksum file and release metadata before publication. It does not rebuild the application.

## 5. Verify the public release

After publication, verify the public `/releases/latest` endpoint shows the intended stable version with exactly one installer asset and the same byte count and SHA-256.

Then test an older installed Raphael version with **Check for updates** and confirm the released installer is discovered.

## Safety boundaries

- Public publication is never automatic.
- The approved installer is never rebuilt during publication.
- The updater validates the published filename, HTTPS GitHub origin, byte count and SHA-256.
- The installer remains unsigned unless code signing is added separately.
- Checksums prove file integrity; they are not independent publisher authentication.
- Compatibility migrations must remain until there is a deliberate supported-upgrade cutoff.
