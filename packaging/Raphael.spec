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
    datas=[(str(app_root/'assets'),'assets'),(str(app_root/'config'),'config'),(str(app_root/'raphael'/'app.py'),'raphael'),(str(app_root/'raphael'/'always_on.py'),'raphael'),(str(app_root/'requirements.txt'),'.')],
    hiddenimports=['pythoncom','pywintypes','win32com.client','sounddevice','pystray._win32','PIL._tkinter_finder'],
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['pytest','IPython'],
    noarchive=False,
)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Raphael',debug=False,bootloader_ignore_signals=False,
    strip=False,upx=False,console=False,disable_windowed_traceback=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Raphael')
