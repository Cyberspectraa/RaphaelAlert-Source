# Release approval compatibility addendum

Date: 2026-09-24
Parent design: `docs/superpowers/specs/2026-09-24-raphael-automatic-release-and-download-design.md`
Parent plan: `docs/superpowers/plans/2026-09-24-raphael-automatic-release-and-download.md`

The parent design requires explicit owner approval *after Windows machine testing* and forbids publication on PR merge or ordinary build. Its initial implementation proposed one manually triggered workflow with required GitHub Actions environment reviewers. GitHub does not offer required environment reviewers to some private-repository plans, so that gate cannot be assumed to work for this private repository.

Implementation substitutes **two independent, manually triggered workflows** without weakening owner approval:

1. `.github/workflows/windows-public-release.yml` builds and scans a PRIVATE versioned candidate, generates final-file SHA-256 metadata and uploads one private EXE + release.json artifact. It has no public release credential and cannot publish.
2. After scanning and acceptance-testing that exact artifact on the owner's Windows machine, the owner separately invokes `.github/workflows/windows-publish-approved.yml` on protected `main`, entering the candidate's successful build run ID and matching version. That second, explicit manual action serves as approval for **that exact tested artifact**, not a standing permission to publish later commits. The publisher independently verifies source-run identity/success, artifact filename/version/size/SHA, public version monotonicity and draft asset readback before making the stable release public. Only this publisher receives the narrowly scoped public-repo release credential, stored as a private-repo Actions secret. Public source never receives the private application.

Neither `push`/PR success nor an ordinary test build can start publication. Keep write access to private main trusted and review branch changes before merge, since a repository secret is readable by manual main-branch workflows controlled by trusted maintainers. This design allows GitHub Free private repositories to use the owner-approval step without upgrading merely for environment-reviewer protections. If GitHub offers stronger required-reviewer protection, it can be added as defense in depth, not as the sole gate. This addendum supersedes only the initial protected-environment workflow mechanism, not the parent design's streaming, security, source-privacy or user-consent requirements.
