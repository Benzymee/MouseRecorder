@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run Setup.bat first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo This .venv was built on another PC, or its Python was removed.
    echo Delete the .venv folder and run Setup.bat again.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Step 1/2 - Compiling recordings into my_flows.json
echo ============================================================
".venv\Scripts\python.exe" compile_flows.py
if errorlevel 1 goto failed

echo.
echo ============================================================
echo  Step 2/2 - Generating FlowTemplates.java for MicroBot
echo ============================================================
".venv\Scripts\python.exe" generate_java.py
if errorlevel 1 goto failed

echo.
echo ============================================================
echo  Done!
echo  Files written to:  microbot-exports\
echo    my_flows.json        - flow data (stats + Java snippet)
echo    FlowTemplates.java   - drop-in MicroBot source file
echo.
echo  To use in MicroBot:
echo    1. Copy FlowTemplates.java into your MicroBot source tree at:
echo         runelite-client\src\main\java\net\runelite\client\plugins\
echo         microbot\util\mouse\naturalmouse\util\FlowTemplates.java
echo    2. Rebuild:
echo         mvn package -pl runelite-client -am -DskipTests
echo.
echo  This copy does not upload anything; the files stay on this PC.
echo ============================================================
echo.
start "" "microbot-exports"
pause
exit /b 0

:failed
echo.
echo Something went wrong. Check the output above.
pause
exit /b 1
