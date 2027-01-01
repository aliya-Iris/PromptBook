@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" goto fallback
start "" ".venv\Scripts\pythonw.exe" "main.py"
exit /b 0

:fallback
where pythonw >nul 2>nul
if errorlevel 1 goto missing
start "" pythonw "main.py"
exit /b 0

:missing
echo Project Python environment not found. Install Python 3.10+ and requirements.txt.
pause
exit /b 1
