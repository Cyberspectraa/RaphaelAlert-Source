# Raphael public installer release setup (source stays private)

## Why publication is a second, manual workflow

GitHub Free private repositories do not support environment secrets or required reviewers; on GitHub Pro/Team, required-reviewer rules are also limited to public repositories. Do not treat an unconfigured environment as a release-approval gate. Instead, run the private `Windows installer candidate` workflow, test its exact ZIP/EXE on your Windows PC, and *then* explicitly dispatch `Publish owner-tested Raphael installer`. A passing build, merge, or artifact upload cannot publish on its own. The public repository receives only the approved EXE and generated release notes, not source code or ZIPs.

## One-time credential configuration (do not paste a token into chat)

1. In your GitHub account's developer settings, create a fine-grained personal access token with repository access **only** to public `Cyberspectraa/RaphaelAlert` and `Contents: Read and write` permission; use an expiration date and rotate it when needed. No private-source repository permission is required for this token.
2. In **private** `Cyberspectraa/RaphaelAlert-Source`, open Settings → Secrets and variables → Actions → New repository secret. Name it `RAPHAEL_PUBLIC_RELEASE_TOKEN` and enter the token value directly in GitHub. Do not put the token in source, the public repo, a release description, logs, or this chat.
3. Keep GitHub Actions workflow editing access restricted to trusted maintainers. The public-publishing workflow reads this token only in its manual publishing step. All workflows use read-only default `GITHUB_TOKEN` permissions.

## Each release

1. In private `RaphaelAlert-Source` → Actions → `Windows installer candidate`, choose branch `main` and enter a new stable X.Y.Z version (e.g. `4.49.1`). Wait for success; failed unit tests, source audits, installer build, or Defender scans block artifact upload.
2. Download that run's `Raphael-Installer-Candidate-UNVERIFIED-X.Y.Z` artifact. On your Windows PC scan the EXE with Microsoft Defender and test an in-place upgrade, settings preservation, TEST ALL, speech, overlay, tray, and Check for updates; do not run a blocked installer or bypass Windows Security. Keep your working previous installer for rollback.
3. Only if owner testing passes: Actions → `Publish owner-tested Raphael installer`. Choose `main`, enter the **same** X.Y.Z version and the **successful private candidate run ID**. The publisher verifies the run is a completed successful manual private build from the same source commit and main branch, downloads exactly its candidate artifact, checks SHA-256 from its SHA256.txt, rescans the EXE, rejects previously published/older versions, and creates a draft release in public RaphaelAlert. It uploads only `Raphael-Setup-X.Y.Z.exe`, checks the uploaded asset metadata, then publishes the stable release with the exact EXE SHA-256 in its notes.
4. Verify the public release has one EXE asset and its notes contain one `Installer SHA-256:` line. Installed Raphael clients can now download that newer version when Check for updates is pressed, and the owner chooses when to click Install update.

A failed upload leaves a draft unpublished for investigation. Never approve publication during a stream. Cached installers are rehashed before launch; the Windows installer will ask the owner to close Raphael before replacing installed files.
