@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Python not found in .venv. See README.md.
    pause
    exit /b 1
)
echo Starting 7TV bot...
".venv\Scripts\python.exe" -X utf8 -u main.py --setup
if errorlevel 1 (
    pause
    exit /b 1
)
exit /b 0
