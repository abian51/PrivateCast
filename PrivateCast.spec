# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import ssl

acme_dir = Path("tools/simple-acme")
acme_files = (
    "wacs.exe", "settings_default.json", "public_suffix_list.dat", "Web_Config.xml",
    "version.txt", "LICENSE", "UPSTREAM.md", "Scripts/README.txt",
)
datas = [("static", "static")] + [
    (str(acme_dir / name), str((acme_dir / name).parent)) for name in acme_files
]
# Some Python distributions load a CA rejection list beside the ssl module.
rejected_cas = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
if rejected_cas.is_file():
    datas.append((str(rejected_cas), "."))

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=datas,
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
    name='PrivateCast',
    icon="assets/PrivateCast.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
