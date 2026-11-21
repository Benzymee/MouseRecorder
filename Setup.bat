@echo off
rem Creates a private .venv next to this file and installs the dependencies.
rem Safe to run again: it repairs a .venv copied from another PC.
setlocal
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"

if not exist "%VPY%" goto rebuild
"%VPY%" -c "import sys" >nul 2>&1
if errorlevel 1 goto rebuild
goto install

:rebuild
if exist ".venv" (
    echo Removing unusable .venv ...
    rmdir /s /q ".venv"
)
where python >nul 2>&1
if errorlevel 1 goto trypy
echo Creating .venv with python ...
python -m venv ".venv"
goto check

:trypy
where py >nul 2>&1
if errorlevel 1 goto nopython
echo Creating .venv with py -3 ...
py -3 -m venv ".venv"

:check
if not exist "%VPY%" goto failed
"%VPY%" -c "import sys" >nul 2>&1
if errorlevel 1 goto failed

:install
echo Installing dependencies ...
"%VPY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed

rem Folders the recorder writes into, created now so they are easy to find.
if not exist "recordings" mkdir "recordings"
if not exist "microbot-exports" mkdir "microbot-exports"

echo.
echo Setup complete. Double-click "Launch Recorder.bat".
pause
exit /b 0

:nopython
echo.
echo No Python found on this PC.
echo Install Python 3.10 or newer (3.11.9 matches the tested build):
echo     https://www.python.org/downloads/
echo Then run Setup.bat again.
pause
exit /b 1

:failed
echo.
echo Setup failed. Python 3.10 or newer and internet access are required.
pause
exit /b 1
