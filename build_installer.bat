@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

echo Installing build dependencies...
python -m pip install -r requirements-build.txt
if errorlevel 1 goto :error

echo Subsetting bundled fonts...
python tools\subset_fonts.py --output build_fonts_subset --clean
if errorlevel 1 goto :error

echo Building onedir VietSub Studio for Windows Installer...
set VIETSUB_BUILD_LAYOUT=onedir
set VIETSUB_SUBSET_FONTS_DIR=build_fonts_subset
python -m PyInstaller --noconfirm --clean --distpath dist_installer --workpath build_installer "VietSub Studio.spec"
if errorlevel 1 goto :error

echo Compiling Windows Setup installer (Inno Setup 6)...
python tools\build_installer.py --source "dist_installer\VietSub Studio" --output release_installer --clean --winget-output release_winget
if errorlevel 1 goto :error

echo.
echo Build complete: release_installer\
echo Winget manifests generated in: release_winget\
pause
exit /b 0

:error
echo.
echo Build failed. See the error above.
pause
exit /b 1
