# Raphael approved public releases

The working installed v4.49.0 is unaffected by this source branch. Do not merge/publish the first new updater until the tests and a private Windows candidate pass on the owner's machine.

## One-time owner configuration

1. In private `Cyberspectraa/RaphaelAlert-Source`, open **Settings → Environments → New environment**. Name it `raphael-public-release`. Configure **Required reviewers** to require explicit owner approval. If your GitHub plan does not offer environment reviewers for a private repository, do not enable unattended publication: stop and choose a manual public-release gate instead. Do not remove the owner approval requirement to make a failed setup work.
2. Create a short-lived fine-grained GitHub personal access token (or suitably scoped GitHub App installation token) with access to **only public** `Cyberspectraa/RaphaelAlert` and its **Contents: read/write** permission. The private repository's default GITHUB_TOKEN cannot publish to the other repository. Never post or paste the token into this chat, issues, source files, CI logs or the public repository.
3. Store the credential in the protected private environment as the secret `RAPHAEL_PUBLIC_RELEASE_TOKEN`, not a regular repository secret. No public-repo source or private token is uploaded with the installer.
4. Keep the private `main` branch owner-reviewed/protected. Ordinary `push`, pull requests and the existing candidate workflow must not publish binaries.

## For each new release

1. Commit and review code on a private feature branch; merge into private `main` only after its tests pass.
2. In the private repository open **Actions → Approved Windows public installer release → Run workflow**. Select `main` and enter the next stable semantic version (for the first real update test, `4.49.1`). Starting the workflow is not an approval to publish any future version.
3. Let the build, source audit, Python tests, packaged-source check, Microsoft Defender scans and Inno Setup compilation finish. If any step fails, stop; do not bypass Defender or publish an older build.
4. Before approving the waiting `publish` job, download the **private** `Raphael-Approval-Pending-X.Y.Z` artifact for this exact run, extract the EXE, scan it on the owner's machine and test it on Windows **when not livestreaming**. Test settings retention, TEST ALL, overlay, tray and updater controls; keep the previous known-good installer as a backup. The environment approval must not be granted until these owner-machine checks pass. If the approval job is not held for review, stop and do not publish.
5. Approve the waiting `publish` job in GitHub. The job downloads that **same** scanned/tested EXE artifact, re-verifies its exact size/SHA-256 and uploads **only** `Raphael-Setup-X.Y.Z.exe` to a **draft** stable release in the public repository. It checks the published asset's name and byte count before changing draft to public. A failed upload leaves an unpublished draft, which must be investigated rather than overwritten.
6. Verify public `https://github.com/Cyberspectraa/RaphaelAlert/releases/latest`: it should show one EXE matching the version, size and `Installer SHA-256:` in release notes. GitHub's automatic source archive is just the public repo's release-site content, not the private application source.
7. With an older installed version, click **Check for updates**. A newer verified installer downloads automatically. **Install update** remains your choice; finish livestreaming before starting the normal Windows installer. Do not bypass Windows Security warnings. An update check for the same published version correctly reports no newer version.

## Boundaries and recovery

No automatic publication on merge, no background polling or resident update helper, no forced app shutdown, no source or credentials in public releases. A SHA-256 posted by the same GitHub account is integrity checking, not independent publisher authentication; the installers are currently unsigned. A stale/missing public-release credential, failed scan, duplicate tag, cancelled owner approval, invalid metadata, incomplete upload or Windows warning should halt that release without touching the currently installed version. Preserve the existing tested installer for manual rollback if necessary.
