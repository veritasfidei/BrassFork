@echo off
echo Building BrassFork distribution...
echo (Chrome for Testing and optional BitTorrent support are downloaded on demand.)
echo.

taskkill /f /im BrassFork.exe >nul 2>&1

pyinstaller --noconfirm --clean --noconsole --onedir --optimize 2 --icon="BrassFork.ico" --add-binary "7z.exe;." --add-binary "7z.dll;." --add-data "BrassFork.ico;." --add-data "BrassFork.png;." --add-data "theme_assets;theme_assets" --add-data "themes;themes" --copy-metadata "curl_cffi" --exclude-module "libtorrent" --exclude-module "cv2" --exclude-module "numpy" --exclude-module "matplotlib" --exclude-module "scipy" --exclude-module "pandas" --exclude-module "torch" --exclude-module "torchvision" --exclude-module "IPython" --exclude-module "PIL" --exclude-module "Pillow" --exclude-module "tkinter" --exclude-module "unittest" --exclude-module "pytest" --exclude-module "PyQt6.QtPdf" --exclude-module "PyQt6.QtNetwork" --exclude-module "PyQt6.QtSql" --exclude-module "PyQt6.QtTest" --exclude-module "PyQt6.QtXml" --exclude-module "PyQt6.QtMultimedia" --exclude-module "PyQt6.QtOpenGL" --exclude-module "PyQt6.QtQml" --exclude-module "PyQt6.QtQuick" --exclude-module "PyQt6.QtSvg" --exclude-module "PyQt6.QtDesigner" --exclude-module "PyQt6.QtHelp" --exclude-module "PyQt6.QtDBus" --exclude-module "PyQt6.QtPrintSupport" --exclude-module "PyQt6.QtWebSockets" --name "BrassFork" pyqt_downloader.py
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
