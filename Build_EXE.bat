@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title Lab Printer WiFi Manager - Powered by ZYY - Build

echo ==============================================
echo   Lab Printer WiFi Manager - Powered by ZYY
echo   Windows x64 EXE build
echo ==============================================

set "SOURCE=HP_Printer_WiFi_V1_5_1.py"
if not exist "%SOURCE%" goto missing
if not exist "build_versioned.py" goto missing
if not exist "version_info_ZYY.txt" goto missing
if not exist "dpi_manifest.xml" goto missing
set "VENV=%CD%\_build_env"
set "VPY=%VENV%\Scripts\python.exe"
if exist "%VPY%" goto checkenv

if exist "C:\Python315\python.exe" (
    "C:\Python315\python.exe" -m venv "%VENV%"
    if errorlevel 1 goto failed
    goto checkenv
)
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv "%VENV%"
    if errorlevel 1 goto failed
    goto checkenv
)
where python >nul 2>&1
if errorlevel 1 goto nopython
python -m venv "%VENV%"
if errorlevel 1 goto failed

:checkenv
if not exist "%VPY%" goto failed
"%VPY%" -c "import sys, struct, platform, tkinter; assert sys.platform=='win32' and struct.calcsize('P')==8 and platform.machine().lower() in ('amd64','x86_64'), 'Use 64-bit x86 Windows Python'; print(sys.version)"
if errorlevel 1 goto failed

"%VPY%" build_versioned.py "%SOURCE%" --check
if errorlevel 1 goto failed

"%VPY%" -m pip install --disable-pip-version-check --upgrade "pyinstaller>=6.22.3,<7" "reportlab>=4.4,<5" "pillow>=12,<13"
if errorlevel 1 goto failed

"%VPY%" build_versioned.py "%SOURCE%"
if errorlevel 1 goto failed

echo.
echo Distribute the corresponding source and license with any binary release.
explorer "%CD%\dist"
pause
exit /b 0

:missing
echo ERROR: Source, build helper, version info or DPI manifest is missing. Extract the entire ZIP first.
goto failed
:nopython
echo ERROR: Python was not found. Install 64-bit Python on the build PC only.
:failed
echo Build did not finish successfully. Review the messages above.
pause
exit /b 1
