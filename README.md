# RaphaelAlert-Source

Private source repository for Raphael TTS / Raphael Alert.

## Maintained areas

- `raphael/` — application runtime, personas, Twitch integration, Windows voices and updater.
- `assets/` — runtime audio and generated official icon outputs.
- `config/` — packaged default configuration and public Twitch client metadata.
- `packaging/` — PyInstaller and Inno Setup definitions.
- `scripts/` — build, installer and guarded public-release tooling.
- `tests/` — regression, security-boundary and release-pipeline tests.
- `docs/` — current operational setup documentation.

## Release path

Normal source changes are built privately by `windows-build.yml`.

A public release requires two separate manual actions on `main`:

1. `windows-public-release.yml` builds and scans the exact installer and uploads a private approval artifact.
2. `windows-publish-approved.yml` accepts only that exact successful candidate from the unchanged current `main`, verifies its approved SHA-256 and byte size, then publishes it to the public `Cyberspectraa/RaphaelAlert` repository.

Never restore automatic public publication or bypass the exact-file approval boundary.
