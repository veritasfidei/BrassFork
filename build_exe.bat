@echo off
setlocal
cd /d "%~dp0"

echo Building BrassFork distribution...
echo (Chrome for Testing and optional BitTorrent support are downloaded on demand.)
echo.

taskkill /f /im BrassFork.exe >nul 2>&1

set "PYI_EXE="
set "PYI_MOD="

if exist "%~dp0.venv\Scripts\pyinstaller.exe" (
    set "PATH=%~dp0.venv\Scripts;%PATH%"
    set "PYI_EXE=%~dp0.venv\Scripts\pyinstaller.exe"
)
if not defined PYI_EXE if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -m PyInstaller --version >nul 2>&1
    if not errorlevel 1 (
        set "PATH=%~dp0.venv\Scripts;%PATH%"
        set "PYI_EXE=%~dp0.venv\Scripts\python.exe"
        set "PYI_MOD=-m PyInstaller"
    )
)
if not defined PYI_EXE if exist "%~dp0venv\Scripts\pyinstaller.exe" (
    set "PATH=%~dp0venv\Scripts;%PATH%"
    set "PYI_EXE=%~dp0venv\Scripts\pyinstaller.exe"
)
if not defined PYI_EXE if exist "%~dp0venv\Scripts\python.exe" (
    "%~dp0venv\Scripts\python.exe" -m PyInstaller --version >nul 2>&1
    if not errorlevel 1 (
        set "PATH=%~dp0venv\Scripts;%PATH%"
        set "PYI_EXE=%~dp0venv\Scripts\python.exe"
        set "PYI_MOD=-m PyInstaller"
    )
)
if not defined PYI_EXE (
    for /f "delims=" %%I in ('where pyinstaller 2^>nul') do if not defined PYI_EXE set "PYI_EXE=%%I"
)
if not defined PYI_EXE (
    python -m PyInstaller --version >nul 2>&1
    if not errorlevel 1 (
        set "PYI_EXE=python"
        set "PYI_MOD=-m PyInstaller"
    )
)
if not defined PYI_EXE (
    py -3.12 -m PyInstaller --version >nul 2>&1
    if not errorlevel 1 (
        set "PYI_EXE=py"
        set "PYI_MOD=-3.12 -m PyInstaller"
    )
)
if not defined PYI_EXE (
    py -m PyInstaller --version >nul 2>&1
    if not errorlevel 1 (
        set "PYI_EXE=py"
        set "PYI_MOD=-m PyInstaller"
    )
)

if not defined PYI_EXE (
    echo ERROR: Could not find PyInstaller in .venv, venv, or PATH.
    echo Install it into your virtual environment with "uv pip install pyinstaller" or "pip install pyinstaller" and try again.
    goto :error
)

echo Using PyInstaller: "%PYI_EXE%" %PYI_MOD%
echo.

"%PYI_EXE%" %PYI_MOD% --noconfirm --clean --noconsole --onedir --optimize 2 --icon="BrassFork.ico" --add-binary "7z.exe;." --add-binary "7z.dll;." --add-data "BrassFork.ico;." --add-data "BrassFork.png;." --add-data "theme_assets;theme_assets" --add-data "themes;themes" --copy-metadata "curl_cffi" --exclude-module "libtorrent" --exclude-module "cv2" --exclude-module "numpy" --exclude-module "matplotlib" --exclude-module "scipy" --exclude-module "pandas" --exclude-module "torch" --exclude-module "torchvision" --exclude-module "IPython" --exclude-module "PIL" --exclude-module "Pillow" --exclude-module "tkinter" --exclude-module "unittest" --exclude-module "pytest" --exclude-module "PyQt6.QtPdf" --exclude-module "PyQt6.QtNetwork" --exclude-module "PyQt6.QtSql" --exclude-module "PyQt6.QtTest" --exclude-module "PyQt6.QtXml" --exclude-module "PyQt6.QtMultimedia" --exclude-module "PyQt6.QtOpenGL" --exclude-module "PyQt6.QtQml" --exclude-module "PyQt6.QtQuick" --exclude-module "PyQt6.QtSvg" --exclude-module "PyQt6.QtDesigner" --exclude-module "PyQt6.QtHelp" --exclude-module "PyQt6.QtDBus" --exclude-module "PyQt6.QtPrintSupport" --exclude-module "PyQt6.QtWebSockets" --exclude-module "PyQt6.QtWebEngineCore" --exclude-module "PyQt6.QtWebEngineWidgets" --exclude-module "PyQt6.QtWebEngineQuick" --exclude-module "PyQt6.QtWebChannel" --exclude-module "PyQt6.QtQuickWidgets" --exclude-module "PyQt6.QtQuick3D" --exclude-module "PyQt6.Qt3DCore" --exclude-module "PyQt6.Qt3DRender" --exclude-module "PyQt6.Qt3DInput" --exclude-module "PyQt6.Qt3DLogic" --exclude-module "PyQt6.Qt3DExtras" --exclude-module "PyQt6.QtBluetooth" --exclude-module "PyQt6.QtPositioning" --exclude-module "PyQt6.QtLocation" --exclude-module "PyQt6.QtSensors" --exclude-module "PyQt6.QtSerialPort" --exclude-module "PyQt6.QtNfc" --exclude-module "PyQt6.QtCharts" --exclude-module "PyQt6.QtDataVisualization" --exclude-module "PyQt6.QtMultimediaWidgets" --exclude-module "PyQt6.QtOpenGLWidgets" --exclude-module "PyQt6.QtSvgWidgets" --exclude-module "PyQt6.QtPdfWidgets" --exclude-module "PyQt6.QtRemoteObjects" --exclude-module "PyQt6.QtStateMachine" --exclude-module "PyQt6.QtSpatialAudio" --exclude-module "PyQt6.QtTextToSpeech" --exclude-module "PyQt6.QtScxml" --name "BrassFork" pyqt_downloader.py
if errorlevel 1 goto :error

echo.
echo Build complete! Distribute the entire 'dist\BrassFork' folder.
pause
exit /b 0

:error
echo.
echo Build failed.
pause
exit /b 1
