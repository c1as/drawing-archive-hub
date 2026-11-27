# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

_launcher_dir = Path(SPECPATH)
_assets = _launcher_dir / 'assets'

a = Analysis(
    [str(_launcher_dir / 'launcher.py')],
    pathex=[str(_launcher_dir)],
    binaries=[],
    datas=[
        (str(_assets / 'launcher_icon.ico'), 'assets'),
        (str(_assets / 'launcher_icon_512.png'), 'assets'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DrawingArchiveHubLauncher',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(_assets / 'launcher_icon.ico'),
)
