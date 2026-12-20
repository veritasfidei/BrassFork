@echo off
echo Building BrassFork distribution...
echo (Chrome for Testing is managed automatically on first boot by chromium_updater.py.)
echo.

taskkill /f /im BrassFork.exe >nul 2>&1

pyinstaller --noconfirm --clean --noconsole --onedir --icon="BrassFork.ico" --add-binary "7z.exe;." --add-binary "7z.dll;." --add-data "BrassFork.ico;." --add-data "BrassFork.png;." --add-data "theme_assets;theme_assets" --add-data "themes;themes" --copy-metadata "curl_cffi" --collect-binaries "libtorrent" --hidden-import "libtorrent" --exclude-module "cv2" --exclude-module "numpy" --exclude-module "matplotlib" --exclude-module "scipy" --exclude-module "pandas" --exclude-module "torch" --exclude-module "torchvision" --exclude-module "IPython" --exclude-module "PIL" --exclude-module "Pillow" --exclude-module "tkinter" --exclude-module "unittest" --exclude-module "pytest" --exclude-module "PyQt6.QtPdf" --exclude-module "PyQt6.QtNetwork" --name "BrassFork" pyqt_downloader.py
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
