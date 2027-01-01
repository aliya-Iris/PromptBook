@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title PromptBook - Build

set "ROOT=%~dp0"
set "PYTHON=%ROOT%.venv\Scripts\python.exe"
set "STAGE=%ROOT%build\release"
set "WORK=%ROOT%build\pyinstaller-work"
set "RELEASE=%STAGE%\PromptBook"
set "TARGET=%ROOT%dist\PromptBook"
set "TARGET_EXE=%TARGET%\PromptBook.exe"
set "TARGET_INTERNAL=%TARGET%\_internal"

echo ============================================================
echo   PromptBook / MiaoJing Grimoire - one-click build
echo   Mode: --onedir --noconsole --noupx
echo ============================================================

if not exist "%PYTHON%" (
    echo [ERROR] Project virtual environment not found: %PYTHON%
    echo         Create .venv in the project folder and install requirements.txt first.
    goto :failed
)

echo [1/5] Checking PySide6, Pillow and PyInstaller ...
"%PYTHON%" -c "import PySide6, PIL, PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo       Missing packages. Installing from requirements.txt ...
    "%PYTHON%" -m pip install --disable-pip-version-check -r "%ROOT%requirements.txt"
    if errorlevel 1 goto :failed
)

if not exist "%ROOT%assets\icon.png" (
    echo [ERROR] Missing icon source: %ROOT%assets\icon.png
    goto :failed
)
echo [2/5] Generating multi-size assets\app.ico from assets\icon.png with Pillow ...
"%PYTHON%" "%ROOT%tools\build_app_icon.py"
if errorlevel 1 (
    echo [ERROR] Could not generate assets\app.ico.
    goto :failed
)

echo [3/5] Preparing clean staging directory ...
if exist "%STAGE%" (
    rmdir /s /q "%STAGE%"
    if exist "%STAGE%" (
        echo [ERROR] Cannot clean old staging directory: %STAGE%
        echo         Close any window using it and try again.
        goto :failed
    )
)
mkdir "%STAGE%" >nul 2>nul
if not exist "%STAGE%" goto :failed

echo [4/5] PyInstaller is collecting app icon, PySide6, Qt image plugins, Pillow and Python ...
"%PYTHON%" -m PyInstaller ^
    --noconfirm --clean --onedir --noconsole --noupx ^
    --name PromptBook ^
    --icon "assets\app.ico" ^
    --add-data "assets\icon.png;assets" ^
    --add-data "assets\app.ico;assets" ^
    --distpath "build\release" ^
    --workpath "build\pyinstaller-work" ^
    --specpath "." ^
    --paths "." ^
    --collect-submodules PIL ^
    --hidden-import PySide6.QtSvg ^
    "main.py"
if errorlevel 1 (
    echo [ERROR] PyInstaller failed. Existing dist\PromptBook was not changed.
    goto :failed
)
if not exist "%RELEASE%\PromptBook.exe" (
    echo [ERROR] Build finished but staged PromptBook.exe was not found.
    goto :failed
)
if not exist "%RELEASE%\_internal" (
    echo [ERROR] Build output is missing the _internal runtime folder.
    goto :failed
)

echo [5/5] Updating dist\PromptBook - keep data, replace program and runtime only ...
tasklist /FI "IMAGENAME eq PromptBook.exe" /NH 2>nul | find /I "PromptBook.exe" >nul
if not errorlevel 1 (
    echo [ERROR] PromptBook.exe is running. Close it completely and run build.bat again.
    echo         Old program and data were not changed.
    goto :failed
)

if not exist "%TARGET%" mkdir "%TARGET%" >nul 2>nul
if not exist "%TARGET%" (
    echo [ERROR] Cannot create target directory: %TARGET%
    goto :failed
)

rem Program files only. Never delete, overwrite or purge dist\PromptBook\data.
if exist "%TARGET_INTERNAL%" (
    rmdir /s /q "%TARGET_INTERNAL%"
    if exist "%TARGET_INTERNAL%" (
        echo [ERROR] Old runtime is in use and cannot be replaced: %TARGET_INTERNAL%
        echo         Close Explorer previews, antivirus scans or other locking programs and retry.
        goto :failed
    )
)
copy /y "%RELEASE%\PromptBook.exe" "%TARGET_EXE%" >nul
if errorlevel 1 (
    echo [ERROR] Cannot write new PromptBook.exe. Existing data was not changed.
    goto :failed
)
xcopy "%RELEASE%\_internal" "%TARGET_INTERNAL%\" /E /I /H /Q /Y >nul
if errorlevel 1 (
    echo [ERROR] Runtime copy incomplete. Check disk space and run build.bat again.
    goto :failed
)

rem First build only: seed packaged data from source data. Existing packaged data is never overwritten.
if not exist "%TARGET%\data" if exist "%ROOT%data\prompts.db" (
    echo       First build: copying existing source data next to the exe ...
    xcopy "%ROOT%data" "%TARGET%\data\" /E /I /H /Q /Y >nul
    if errorlevel 1 (
        echo [ERROR] Could not initialize dist\PromptBook\data. Copy the data folder next to the exe manually.
        goto :failed
    )
)

echo.
echo ============================================================
echo   BUILD SUCCEEDED
echo   Program: %TARGET_EXE%
echo   Data:    %TARGET%\data\
echo   For backup, copy this data folder only.
echo   Re-running build.bat replaces exe and _internal and keeps data.
echo ============================================================
endlocal
exit /b 0

:failed
echo.
echo Build did not complete. Read the error above, fix it, then retry.
endlocal
exit /b 1
