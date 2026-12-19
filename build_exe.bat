@echo off
setlocal

cd /d "%~dp0"

if defined AIPET_PYTHON (
    set "PYTHON_EXE=%AIPET_PYTHON%"
) else (
    set "PYTHON_EXE=python"
)

echo [AIpet] Checking Python and PyInstaller...
"%PYTHON_EXE%" --version
if errorlevel 1 (
    echo [ERROR] Python executable not found: %PYTHON_EXE%
    echo [HINT] Activate your virtual/conda environment or set AIPET_PYTHON before running.
    exit /b 1
)

for %%I in ("%PYTHON_EXE%") do set "PYTHON_DIR=%%~dpI"
if exist "%PYTHON_DIR%Library\bin" set "PATH=%PYTHON_DIR%Library\bin;%PYTHON_DIR%DLLs;%PATH%"

"%PYTHON_EXE%" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller is not installed in this Python environment.
    echo [HINT] Run: "%PYTHON_EXE%" -m pip install pyinstaller
    exit /b 1
)

tasklist /FI "IMAGENAME eq AIpet.exe" 2>nul | find /I "AIpet.exe" >nul
if not errorlevel 1 (
    echo [ERROR] AIpet.exe is currently running. Please quit AIpet from the system tray before building.
    exit /b 1
)

if exist "build" rmdir /s /q "build"
if exist "dist\AIpet" rmdir /s /q "dist\AIpet"

echo [AIpet] Building standalone onedir executable...
"%PYTHON_EXE%" -m PyInstaller --clean --noconfirm "AIpet.spec"
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    exit /b 1
)

if not exist "dist\AIpet\assets\skins" mkdir "dist\AIpet\assets\skins"
if not exist "dist\AIpet\assets\builtin_skins" mkdir "dist\AIpet\assets\builtin_skins"
copy /y "assets\app_icon.ico" "dist\AIpet\assets\app_icon.ico" >nul
if exist "assets\builtin_skins\*" copy /y "assets\builtin_skins\*" "dist\AIpet\assets\builtin_skins\" >nul

echo [AIpet] Build succeeded: "%~dp0dist\AIpet\AIpet.exe"
endlocal
exit /b 0
