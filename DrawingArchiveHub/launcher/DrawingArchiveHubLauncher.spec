# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import runpy
import tempfile

_launcher_dir = Path(SPECPATH)
_assets = _launcher_dir / 'assets'

# 版本号来自 launcher_version.py，避免 UI 显示与文件属性不一致
_ver = runpy.run_path(str(_launcher_dir / 'launcher_version.py'))
_ver_tuple = _ver['VERSION']
_ver_full = '.'.join(str(x) for x in _ver_tuple)
_version_file = Path(tempfile.gettempdir()) / 'dah_launcher_version_info.txt'
_version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={_ver_tuple!r},
    prodvers={_ver_tuple!r},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'DrawingArchiveHub'),
        StringStruct('FileDescription', '{_ver['FILE_DESCRIPTION']}'),
        StringStruct('FileVersion', '{_ver_full}'),
        StringStruct('InternalName', 'DrawingArchiveHubLauncher'),
        StringStruct('LegalCopyright', 'Local build'),
        StringStruct('OriginalFilename', 'DrawingArchiveHubLauncher.exe'),
        StringStruct('ProductName', '{_ver['APP_NAME']}'),
        StringStruct('ProductVersion', '{_ver_full}'),
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding='utf-8')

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
    version=str(_version_file),
)
