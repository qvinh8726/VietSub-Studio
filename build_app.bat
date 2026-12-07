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

echo Building VietSub Studio...
set VIETSUB_BUILD_LAYOUT=onedir
set VIETSUB_SUBSET_FONTS_DIR=build_fonts_subset
python -m PyInstaller --noconfirm --clean "VietSub Studio.spec"
if errorlevel 1 goto :error

echo.
echo Build complete: dist\VietSub Studio\VietSub Studio.exe
pause
exit /b 0

:error
echo.
echo Build failed. See the error above.
pause
exit /b 1
