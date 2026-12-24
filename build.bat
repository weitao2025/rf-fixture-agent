@echo off
setlocal EnableExtensions

rem Build a portable Windows bundle:
rem   dist\RFFixtureAgent\RFFixtureAgent.exe          (PySide6 GUI)
rem   dist\RFFixtureAgent\rf-fixture-agent-cli.exe  (core CLI, called by GUI)
rem
rem The GUI never imports PCB logic.  It launches the CLI executable as a
rem child process so the command-line workflow remains independently usable.

cd /d "%~dp0"
set "ROOT=%CD%"
set "VENV=%ROOT%\.venv-gui"
set "PYTHON=%VENV%\Scripts\python.exe"
set "DIST=%ROOT%\dist\RFFixtureAgent"

if not exist "%PYTHON%" (
    echo [1/5] Creating Python virtual environment...
    where py >nul 2>nul
    if errorlevel 1 (
        where python >nul 2>nul
        if errorlevel 1 (
            echo ERROR: Python 3.10+ is required to build this project.
            exit /b 1
        )
        python -m venv "%VENV%"
    ) else (
        py -3 -m venv "%VENV%"
    )
) else (
    echo [1/5] Reusing existing build environment.
)

echo [2/5] Installing dependencies...
"%PYTHON%" -m pip install --upgrade pip
if errorlevel 1 goto :fail
"%PYTHON%" -m pip install -r "%ROOT%\requirements.txt" -r "%ROOT%\requirements-gui.txt"
if errorlevel 1 goto :fail

if not exist "%DIST%" mkdir "%DIST%"

echo [3/5] Building the core CLI executable...
"%PYTHON%" -m PyInstaller ^
    --noconfirm --clean --onefile --console ^
    --name rf-fixture-agent-cli ^
    --distpath "%DIST%" ^
    --workpath "%ROOT%\build\cli" ^
    --specpath "%ROOT%\build\cli" ^
    --paths "%ROOT%\src" ^
    --add-data "%ROOT%\config;config" ^
    --add-data "%ROOT%\scripts;scripts" ^
    --add-data "%ROOT%\js;js" ^
    --add-data "%ROOT%\sample;sample" ^
    --add-data "%ROOT%\src\rf_fixture_agent\report\templates;rf_fixture_agent\report\templates" ^
    "%ROOT%\run_cli.py"
if errorlevel 1 goto :fail

echo [4/5] Building the PySide6 GUI executable...
"%PYTHON%" -m PyInstaller ^
    --noconfirm --clean --onefile --windowed ^
    --name RFFixtureAgent ^
    --distpath "%DIST%" ^
    --workpath "%ROOT%\build\gui" ^
    --specpath "%ROOT%\build\gui" ^
    --paths "%ROOT%\src" ^
    --collect-submodules rf_fixture_gui ^
    --add-data "%ROOT%\config;config" ^
    --add-data "%ROOT%\scripts;scripts" ^
    --add-data "%ROOT%\js;js" ^
    --add-data "%ROOT%\sample;sample" ^
    "%ROOT%\run_gui.py"
if errorlevel 1 goto :fail

echo [5/5] Copying documentation and demo project...
if exist "%ROOT%\README.md" copy /Y "%ROOT%\README.md" "%DIST%\README.md" >nul
if exist "%ROOT%\docs\gui.md" copy /Y "%ROOT%\docs\gui.md" "%DIST%\gui-usage.md" >nul
if exist "%ROOT%\config" xcopy "%ROOT%\config" "%DIST%\config" /E /I /Y >nul
if exist "%ROOT%\scripts" xcopy "%ROOT%\scripts" "%DIST%\scripts" /E /I /Y >nul
if exist "%ROOT%\js" xcopy "%ROOT%\js" "%DIST%\js" /E /I /Y >nul
if exist "%ROOT%\sample" xcopy "%ROOT%\sample" "%DIST%\sample" /E /I /Y >nul

echo.
echo Build completed successfully.
echo GUI: "%DIST%\RFFixtureAgent.exe"
echo CLI: "%DIST%\rf-fixture-agent-cli.exe"
echo.
exit /b 0

:fail
echo.
echo Build failed. Review the messages above.
exit /b 1
