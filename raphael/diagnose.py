import os, re, sys
from pathlib import Path
BASE=Path(__file__).resolve().parent.parent
try:
    source=(BASE/'raphael'/'app.py').read_text(encoding='utf-8',errors='replace')
    match=re.search(r'^VERSION\s*=\s*[\"\']([^\"\']+)', source, re.M)
    VERSION=match.group(1) if match else 'unknown'
except Exception:
    VERSION='unknown'
if os.name == 'nt':
    local = os.environ.get('LOCALAPPDATA')
    if local:
        DATA_DIR = Path(local) / 'RaphaelTTS'
    else:
        profile = Path(os.environ.get('USERPROFILE') or Path.home())
        DATA_DIR = profile / 'AppData' / 'Local' / 'RaphaelTTS'
else:
    DATA_DIR = BASE / 'data'

SETTINGS=DATA_DIR/'settings.json'
LOGS=BASE/'logs'; LOGS.mkdir(exist_ok=True)
OUT=LOGS/'diagnostic.txt'
lines=[f"Raphael TTS v{VERSION} diagnostic",f"Python: {sys.version}",f"Platform: {sys.platform}",f"Response engine: deterministic local templates; no generative-AI/model client",f"Persistent data folder: {DATA_DIR}",f"Persistent settings: {SETTINGS} | exists={SETTINGS.exists()}"]
for name in ('websocket','sounddevice','numpy','win32com.client','pythoncom','pystray','PIL'):
    try:
        __import__(name); lines.append(f"IMPORT OK: {name}")
    except Exception as e: lines.append(f"IMPORT FAIL: {name}: {e!r}")
try:
    import sounddevice as sd
    outs=[(i,d['name']) for i,d in enumerate(sd.query_devices()) if int(d.get('max_output_channels',0))>0]
    lines.append(f"Audio outputs: {len(outs)}")
    lines.extend([f"  [{i}] {n}" for i,n in outs])
except Exception as e: lines.append(f"Audio enumeration error: {e!r}")
try:
    import pythoncom, win32com.client
    pythoncom.CoInitialize(); sp=win32com.client.Dispatch('SAPI.SpVoice'); vs=sp.GetVoices();
    lines.append(f"SAPI voices: {vs.Count}")
    for i in range(vs.Count): lines.append(f"  {vs.Item(i).GetDescription()}")
    pythoncom.CoUninitialize()
except Exception as e: lines.append(f"SAPI error: {e!r}")

try:
    sys.path.insert(0, str(BASE/'raphael'))
    from always_on import WindowsStartupManager, tray_library_available
    mgr=WindowsStartupManager(BASE)
    lines.append(f"Tray library: {tray_library_available()}")
    lines.append(f"Windows auto-start: {mgr.is_enabled() if os.name=='nt' else 'n/a'}")
    lines.append(f"Windows auto-start mechanism: {mgr.mechanism(force=True) if os.name=='nt' else 'n/a'}")
except Exception as e:
    lines.append(f"Always-on runtime check error: {e!r}")

lines.append("Persistent viewer/event history: REMOVED; legacy raphael.db and live-event proof files are not accessed")
OUT.write_text('\n'.join(lines),encoding='utf-8')
print('\n'.join(lines)); print(f"\nSaved to: {OUT}")
try: os.startfile(str(OUT))
except Exception: pass
