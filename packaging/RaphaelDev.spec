# -*- mode: python ; coding: utf-8 -*-
# Standard, non-UPX, onedir PyInstaller build. Run from repository root.
from pathlib import Path
root=Path(SPECPATH).resolve()
app_root=root.parent
block_cipher=None

a=Analysis(
    [str(app_root/'raphael'/'launcher.py')],
    pathex=[str(app_root/'raphael')],
    binaries=[],
    # Only runtime data belongs here. Application modules are bundled by
    # PyInstaller; adding .py files as data would expose plaintext source.
    datas=[(str(app_root/'assets'),'assets'),(str(app_root/'config'),'config')],
    hiddenimports=[
        'pythoncom','pywintypes','win32com.client','sounddevice','pystray._win32','PIL._tkinter_finder',
        'winrt.windows.media.speechsynthesis','winrt.windows.storage.streams',
    ],
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['pytest','IPython'],
    noarchive=False,
)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='RaphaelDev',debug=False,bootloader_ignore_signals=False,
    strip=False,upx=False,console=False,disable_windowed_traceback=False,
    icon=str(app_root/'assets'/'raphael.ico'))
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='RaphaelDev')
