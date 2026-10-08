# Raphael TTS Dev channel

Raphael now has two deliberately separate development channels:

- **main** — the normal/stable multi-persona application.
- **dev** — the experimental Raphael-only application for custom voice work.

## Dev behaviour

The Dev build is named **Raphael TTS Dev** and packages as **RaphaelDev.exe**.

It:

- exposes only Raphael in the persona selector;
- forces saved persona state back to Raphael;
- enables the custom Raphael voice runtime by default;
- auto-detects `raphael.voicepack.zip` when it is placed beside `RaphaelDev.exe`;
- stores settings, Twitch credentials, logs, and cache under
  `%LOCALAPPDATA%\RaphaelTTSDev`;
- does not overwrite the normal app's `%LOCALAPPDATA%\RaphaelTTS` data;
- is a private development channel, not a public release channel.

The voice pack is intentionally not committed to source. For a test bundle,
put the finished `raphael.voicepack.zip` beside `RaphaelDev.exe`.

## Build

```powershell
.\scripts\build-windows-dev.ps1
```

Output:

```text
dist\RaphaelDev\RaphaelDev.exe
```

Normal builds continue to use `main` and `scripts/build-windows.ps1`.
