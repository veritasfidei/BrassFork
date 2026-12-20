# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import copy_metadata

datas = [('BrassFork.ico', '.'), ('BrassFork.png', '.'), ('theme_assets', 'theme_assets'), ('themes', 'themes')]
datas += copy_metadata('curl_cffi')


a = Analysis(
    ['pyqt_downloader.py'],
    pathex=[],
    binaries=[('7z.exe', '.'), ('7z.dll', '.')],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['libtorrent', 'cv2', 'numpy', 'matplotlib', 'scipy', 'pandas', 'torch', 'torchvision', 'IPython', 'PIL', 'Pillow', 'tkinter', 'unittest', 'pytest', 'PyQt6.QtPdf', 'PyQt6.QtNetwork'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='BrassFork',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['BrassFork.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='BrassFork',
)
