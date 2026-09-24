# Raphael: private candidate and separately approved public releases

Your installed working v4.49.0 remains unchanged while PR #8 is reviewed. Do not publish the new updater until a fresh private Windows candidate has passed both runner security checks and owner Windows acceptance tests.

## Why publication is a separate workflow

GitHub private repositories on some plans cannot enforce Required reviewers on an Actions environment. Therefore **building never publishes**. Publishing requires the owner to deliberately start a *second*, separate manual workflow and supply the successful private build run ID and matching version *after testing the exact downloaded installer on Windows*. A source merge or successful CI check never triggers a public release. There is no extra local process, AI server, manual EXE upload, or paid-plan requirement.

## One-time credential setup — performed by the owner in GitHub

1. Keep `Cyberspectraa/RaphaelAlert-Source` private and restrict write access to trusted maintainers; branch protection and review for `main` are strongly advised. Anyone who can modify trusted main or manually invoke the public-publish workflow could otherwise abuse its publication credential. On plans without protection, limit private repository collaborators and keep the secret disabled when not publishing.
2. Create a fine-grained token or GitHub App installation credential limited to **only public repository** `Cyberspectraa/RaphaelAlert`, with **Contents: read and write**. Prefer a short expiration. Never paste tokens into chat, issues, source, workflow inputs, CI logs or public releases. The normal private-repo `GITHUB_TOKEN` cannot write releases to another repository.
3. In the **private repository**, go to **Settings → Secrets and variables → Actions → New repository secret**; name it `RAPHAEL_PUBLIC_RELEASE_TOKEN` and save the limited token. This is needed only by the explicitly manual `windows-publish-approved.yml` workflow. Do **not** use an automatic trigger or put this credential into any build/candidate/PR workflow. If your plan permits environment-level secrets and reviewer protections, those may add a further gate, but the distinct manual publisher is still required.

## Build an owner-tested private candidate

1. Review and merge a tested private feature branch to private `main` only after checking its source and passing CI. This does **not** publish a public release.
2. Open **Actions → Raphael private release candidate (no publication) → Run workflow** in the private repository, select `main`, enter a new version such as `4.49.1`, and run it.
3. Wait until the source audit, tests, packaging source-file check, two Defender scans and Inno Setup installation build complete successfully. A scan failure or update failure must halt publication. The workflow uploads a private artifact named `Raphael-Approval-Pending-X.Y.Z` containing the installer EXE and release.json; no source or private logs go into the public release.
4. Download that PRIVATE artifact, extract the exact `Raphael-Setup-X.Y.Z.exe`, scan it on your Windows PC, install over the previous release **when not livestreaming**, and verify settings, TEST ALL, voice/audio routing, overlay, tray and update controls. Save the previous known-good installer as a rollback option. Check the release.json version and checksum match the tested EXE. **Record the successful build run ID** from its Actions page; the publication workflow needs that ID.

## Publish the exact owner-approved installer without another upload

1. Only once your PC tests pass, open **Actions → Publish owner-approved Raphael candidate → Run workflow**. Select `main`, enter the successful **private candidate build run ID** and the **same version** you just tested. Manually launching this distinct workflow is your release approval. Never publish an untested artifact.
2. The publisher verifies that the source run completed successfully as the expected private release candidate workflow on `main`, downloads only its named artifact, checks the exact version, installer filename, byte count and SHA-256, re-verifies the checksum before uploading, rejects stale/duplicate public version tags, creates an unpublished draft, uploads **one installer EXE** to public `RaphaelAlert`, validates the uploaded asset, then publishes it. If upload or validation fails, an unpublished draft remains for investigation; never overwrite the previous known-good release.
3. Open `https://github.com/Cyberspectraa/RaphaelAlert/releases/latest` and verify the stable version, exactly one EXE, its byte count and the `Installer SHA-256:` release-note line. Public GitHub source archives refer only to the public release-site repository, not your private app source.
4. With an older *new-updater-enabled* Raphael installed, click **Check for updates**; the newer verified installer downloads automatically. Choose **Install update** whenever you have finished streaming. Inno Setup can ask you to exit Raphael from the system tray; Raphael does not silently close itself or skip Windows Security.

## Boundaries

Checksums posted by the same GitHub account are integrity checks, not independent proof of publisher identity. The installer is currently unsigned. No automatic publisher on PR/merge, unattended install, forced process termination, resident update daemon, manual public upload, or bypass of antivirus warnings. If the private artifact expires, build/test a new one and explicitly approve the new run ID rather than silently rebuilding different bytes under the same published version.
