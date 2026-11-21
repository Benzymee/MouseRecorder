@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Run Setup.bat first.
    pause
    exit /b 1
)
rem A .venv keeps an absolute path to the Python it was built from, so it breaks
rem when the folder is copied to another PC. Check before starting silently.
".venv\Scripts\python.exe" -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo This .venv was built on another PC, or its Python was removed.
    echo Delete the .venv folder and run Setup.bat again.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "tray_recorder.py"
