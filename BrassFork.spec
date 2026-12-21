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
    excludes=['libtorrent', 'cv2', 'numpy', 'matplotlib', 'scipy', 'pandas', 'torch', 'torchvision', 'IPython', 'PIL', 'Pillow', 'tkinter', 'unittest', 'pytest', 'PyQt6.QtPdf', 'PyQt6.QtNetwork', 'PyQt6.QtSql', 'PyQt6.QtTest', 'PyQt6.QtXml', 'PyQt6.QtMultimedia', 'PyQt6.QtOpenGL', 'PyQt6.QtQml', 'PyQt6.QtQuick', 'PyQt6.QtSvg', 'PyQt6.QtDesigner', 'PyQt6.QtHelp', 'PyQt6.QtDBus', 'PyQt6.QtPrintSupport', 'PyQt6.QtWebSockets', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets', 'PyQt6.QtWebEngineQuick', 'PyQt6.QtWebChannel', 'PyQt6.QtQuickWidgets', 'PyQt6.QtQuick3D', 'PyQt6.Qt3DCore', 'PyQt6.Qt3DRender', 'PyQt6.Qt3DInput', 'PyQt6.Qt3DLogic', 'PyQt6.Qt3DExtras', 'PyQt6.QtBluetooth', 'PyQt6.QtPositioning', 'PyQt6.QtLocation', 'PyQt6.QtSensors', 'PyQt6.QtSerialPort', 'PyQt6.QtNfc', 'PyQt6.QtCharts', 'PyQt6.QtDataVisualization', 'PyQt6.QtMultimediaWidgets', 'PyQt6.QtOpenGLWidgets', 'PyQt6.QtSvgWidgets', 'PyQt6.QtPdfWidgets', 'PyQt6.QtRemoteObjects', 'PyQt6.QtStateMachine', 'PyQt6.QtSpatialAudio', 'PyQt6.QtTextToSpeech', 'PyQt6.QtScxml'],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [('O', None, 'OPTION'), ('O', None, 'OPTION')],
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
