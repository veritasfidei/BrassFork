@echo off
setlocal
cd /d "%~dp0"

echo Building BrassFork distribution...
echo (Chrome for Testing and optional BitTorrent support are downloaded on demand.)
echo.

taskkill /f /im BrassFork.exe >nul 2>&1

set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "UV_EXE="

for /f "delims=" %%I in ('where uv 2^>nul') do if not defined UV_EXE set "UV_EXE=%%I"
if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_EXE if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.cargo\bin\uv.exe"

if not exist "%VENV_PY%" (
    echo Creating local build virtual environment ^(.venv^)...
    if defined UV_EXE (
        "%UV_EXE%" venv "%VENV_DIR%" --python 3.12
        if errorlevel 1 "%UV_EXE%" venv "%VENV_DIR%"
    ) else (
        py -3.12 --version >nul 2>&1
        if not errorlevel 1 (
            py -3.12 -m venv "%VENV_DIR%"
        ) else (
            py -3 --version >nul 2>&1
            if not errorlevel 1 (
                py -3 -m venv "%VENV_DIR%"
            ) else (
                python --version >nul 2>&1
                if not errorlevel 1 (
                    python -m venv "%VENV_DIR%"
                ) else (
                    echo ERROR: Python 3 or uv is required to build BrassFork from source.
                    echo Install Python 3.12 from https://www.python.org/downloads/ or uv from https://docs.astral.sh/uv/ and re-run build_exe.bat.
                    goto :error
                )
            )
        )
    )
    if not exist "%VENV_PY%" goto :error
)

set "PATH=%VENV_DIR%\Scripts;%PATH%"

"%VENV_PY%" -c "import PyQt6, curl_cffi, nodriver, PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo Installing build dependencies into .venv ^(first-time setup^)...
    if defined UV_EXE (
        "%UV_EXE%" pip install --python "%VENV_PY%" -r requirements.txt pyinstaller
    ) else (
        "%VENV_PY%" -m pip install --upgrade pip
        "%VENV_PY%" -m pip install -r requirements.txt pyinstaller
    )
    if errorlevel 1 goto :error
)

echo Using Python: "%VENV_PY%"
echo.

"%VENV_PY%" -m PyInstaller --noconfirm --clean --noconsole --onedir --noupx --optimize 2 --specpath build --version-file="version_info.txt" --icon="BrassFork.ico" --add-binary "7z.exe;." --add-binary "7z.dll;." --add-data "BrassFork.ico;." --add-data "BrassFork.png;." --add-data "theme_assets;theme_assets" --add-data "themes;themes" --copy-metadata "curl_cffi" --exclude-module "libtorrent" --exclude-module "cv2" --exclude-module "numpy" --exclude-module "matplotlib" --exclude-module "scipy" --exclude-module "pandas" --exclude-module "torch" --exclude-module "torchvision" --exclude-module "IPython" --exclude-module "PIL" --exclude-module "Pillow" --exclude-module "tkinter" --exclude-module "unittest" --exclude-module "pytest" --exclude-module "PyQt6.QtPdf" --exclude-module "PyQt6.QtNetwork" --exclude-module "PyQt6.QtSql" --exclude-module "PyQt6.QtTest" --exclude-module "PyQt6.QtXml" --exclude-module "PyQt6.QtMultimedia" --exclude-module "PyQt6.QtOpenGL" --exclude-module "PyQt6.QtQml" --exclude-module "PyQt6.QtQuick" --exclude-module "PyQt6.QtSvg" --exclude-module "PyQt6.QtDesigner" --exclude-module "PyQt6.QtHelp" --exclude-module "PyQt6.QtDBus" --exclude-module "PyQt6.QtPrintSupport" --exclude-module "PyQt6.QtWebSockets" --exclude-module "PyQt6.QtWebEngineCore" --exclude-module "PyQt6.QtWebEngineWidgets" --exclude-module "PyQt6.QtWebEngineQuick" --exclude-module "PyQt6.QtWebChannel" --exclude-module "PyQt6.QtQuickWidgets" --exclude-module "PyQt6.QtQuick3D" --exclude-module "PyQt6.Qt3DCore" --exclude-module "PyQt6.Qt3DRender" --exclude-module "PyQt6.Qt3DInput" --exclude-module "PyQt6.Qt3DLogic" --exclude-module "PyQt6.Qt3DExtras" --exclude-module "PyQt6.QtBluetooth" --exclude-module "PyQt6.QtPositioning" --exclude-module "PyQt6.QtLocation" --exclude-module "PyQt6.QtSensors" --exclude-module "PyQt6.QtSerialPort" --exclude-module "PyQt6.QtNfc" --exclude-module "PyQt6.QtCharts" --exclude-module "PyQt6.QtDataVisualization" --exclude-module "PyQt6.QtMultimediaWidgets" --exclude-module "PyQt6.QtOpenGLWidgets" --exclude-module "PyQt6.QtSvgWidgets" --exclude-module "PyQt6.QtPdfWidgets" --exclude-module "PyQt6.QtRemoteObjects" --exclude-module "PyQt6.QtStateMachine" --exclude-module "PyQt6.QtSpatialAudio" --exclude-module "PyQt6.QtTextToSpeech" --exclude-module "PyQt6.QtScxml" --name "BrassFork" pyqt_downloader.py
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
