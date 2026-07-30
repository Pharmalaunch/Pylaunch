@echo off
REM Double-click this file to open PharmaLayout.
REM
REM The first run takes a couple of minutes: it builds a private Python
REM environment inside this folder so nothing on the rest of the machine is
REM touched. Every run after that starts in a second or two.

setlocal
cd /d "%~dp0"

set "VENV=.venv"
set "PYEXE="

for %%P in (py python) do (
    if not defined PYEXE (
        %%P -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
        if not errorlevel 1 set "PYEXE=%%P"
    )
)

if not defined PYEXE (
    echo.
    echo   PharmaLayout needs Python 3.12 or newer, and this PC does not have it.
    echo.
    echo   Install it once from https://www.python.org/downloads/windows/
    echo   Tick "Add python.exe to PATH" during the install,
    echo   then double-click this file again.
    echo.
    pause
    exit /b 1
)

if not exist "%VENV%" (
    echo   First run: setting up. This takes a couple of minutes.
    %PYEXE% -m venv "%VENV%"
)

call "%VENV%\Scripts\activate.bat"

python -c "import pharma_layout" >nul 2>&1
if errorlevel 1 (
    echo   Installing PharmaLayout...
    python -m pip install --quiet --upgrade pip
    python -m pip install --quiet -e .
)

echo.
python -m pharma_layout.launch
echo.
echo   PharmaLayout has stopped.
pause
