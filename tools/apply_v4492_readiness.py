"""One-time, guarded Stage 9 source fix for the private Twitch development branch.

This script never runs in Raphael. It refuses to edit an unexpected app revision
and never changes installer/upgrade/user-data behaviour. CI tests must pass
BEFORE any caller commits or pushes its changes.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

EXPECTED_BLOBS = {
    'raphael/app.py': '17b2a87736cd11f7327289acced617dbc661ad90',
    'scripts/build-windows.ps1': 'bed2baa7e06d6d784b13171cad1e99f5252ac824',
    'scripts/build-installer.ps1': '133d3197329e90d3fdbbc1d728d9eeb57febe414',
    'packaging/Raphael.iss': 'afe6a4f9634575cf1806b08ab6452f35f1af4321',
}


def replace_once(source: str, before: str, after: str, label: str) -> str:
    if source.count(before) != 1:
        raise RuntimeError(f'Unexpected {label} source; refusing patch')
    return source.replace(before, after, 1)


def apply(root: Path) -> None:
    root = Path(root).resolve()
    branch = subprocess.check_output(
        ['git', 'branch', '--show-current'], cwd=root, text=True).strip()
    if branch != 'feature/v4.49.2-twitch-integration':
        raise RuntimeError('Refusing to edit outside the private Twitch feature branch')
    staged = {}
    for name, expected in EXPECTED_BLOBS.items():
        actual = subprocess.check_output(['git', 'rev-parse', 'HEAD:' + name],
                                         cwd=root, text=True).strip()
        if actual != expected:
            raise RuntimeError(f'{name} changed since review; refusing patch')
        if subprocess.run(['git', 'diff', '--quiet', '--', name], cwd=root,
                          check=False).returncode != 0:
            raise RuntimeError(f'{name} has uncommitted edits; refusing patch')
        staged[name] = (root / name).read_text(encoding='utf-8')

    app = replace_once(staged['raphael/app.py'],
                       'VERSION = "4.48.0"', 'VERSION = "4.49.2"', 'app version')
    old_start = ('        try:\n'
                 '            app_text = (BASE / "raphael" / "app.py").read_text('
                 'encoding="utf-8", errors="replace").casefold()\n')
    start = app.index(old_start)
    old_end = '        if failures:\n            return "FAIL", "; ".join(failures[:8])\n'
    end = app.index(old_end, start)
    previous = app[start:end]
    required = ('retired_tokens = (', 'retired_artifacts = [',
                'always_on_text = (BASE / "raphael" / "always_on.py")')
    if not all(value in previous for value in required):
        raise RuntimeError('Privacy source block changed since review; refusing patch')

    replacement = '''        # The portable EXE excludes plaintext Python source by design. On an
        # installed build verify active runtime state and excluded artifacts;
        # during source runs retain both source-code audits (including failures
        # when expected source is missing). Build tests audit source before
        # packaging, so a missing packaged .py is not evidence of a privacy leak.
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            retired_modules = ("discord", "anime_memory", "canon_memory", "viewer_memory")
            if any(name == prefix or name.startswith(prefix + ".")
                   for name in tuple(sys.modules) for prefix in retired_modules):
                failures.append("retired Discord/viewer-memory module loaded")
            if hasattr(self, "memory"):
                failures.append("retired viewer-memory runtime object exists")
        else:
            try:
                app_text = (BASE / "raphael" / "app.py").read_text(
                    encoding="utf-8", errors="replace").casefold()
                retired_tokens = (
                    "class " + "viewer" + "memory",
                    "import " + "sqlite3",
                    "self." + "memory",
                    "create table if not exists " + "viewers",
                    "create table if not exists " + "events",
                )
                for token in retired_tokens:
                    if token in app_text:
                        failures.append(f"retired viewer-memory runtime token remains: {token}")
                        break
            except Exception as exc:
                failures.append(f"could not audit viewer-memory boundary: {exc!r}")
        retired_artifacts = [BASE / "raphael" / "anime_memory.py", BASE / "anime_memory_seed.zip", BASE / "Open-Anime-Memory.bat"]
        if any(path.exists() for path in retired_artifacts):
            failures.append("retired anime/canon memory package artifacts are still present")
        if not frozen:
            try:
                always_on_text = (BASE / "raphael" / "always_on.py").read_text(
                    encoding="utf-8", errors="replace").casefold()
                if "discordbridge" in always_on_text or "discord.py" in always_on_text:
                    failures.append("Discord bridge/runtime code remains in always_on.py")
            except Exception as exc:
                failures.append(f"could not audit always_on.py: {exc!r}")
'''
    app = app[:start] + replacement + app[end:]
    app = replace_once(app,
        '        return "PASS", "stream-only boundary enforced • Discord/anime/viewer-memory runtimes absent • no event-history database/live-event proof access • no retired subsystem settings • legacy local files left untouched"',
        '        return "PASS", ("stream-only runtime boundary checks passed • no retired subsystem settings or loaded modules • packaged Python source intentionally absent" if frozen else "stream-only source and runtime boundary checks passed • no retired subsystem settings • legacy local files left untouched")',
        'privacy diagnostic result')
    staged['raphael/app.py'] = app
    for name in ('scripts/build-windows.ps1', 'scripts/build-installer.ps1'):
        staged[name] = replace_once(staged[name],
            "param([string]$Version = '4.48.0')",
            "param([string]$Version = '4.49.2')", name + ' version')
    staged['packaging/Raphael.iss'] = replace_once(
        staged['packaging/Raphael.iss'], '#define MyAppVersion "4.48.0"',
        '#define MyAppVersion "4.49.2"', 'Inno version fallback')
    # All guards and textual substitutions have succeeded before touching disk.
    for name, content in staged.items():
        (root / name).write_text(content, encoding='utf-8', newline='\n')
    print('Prepared four Stage 9 files; run complete Windows tests before committing.')


if __name__ == '__main__':
    apply(Path(__file__).resolve().parents[1])
