@echo off
REM Double-click this file to open PharmaLayout.
REM
REM It checks the four things it needs, fixes what it can, and tells you
REM plainly what it cannot. Nothing is installed without asking you first:
REM this script runs on your machine, and a program that changes your machine
REM while you watch a progress bar is not one you should have to trust.

setlocal enabledelayedexpansion
cd /d "%~dp0"
title PharmaLayout

set "NEEDS=3.12"
set "VENV=.venv"
set "PYTHON="

cls
echo.
echo   PharmaLayout
echo   Equipment Matrix in, conceptual facility floor plan out.
echo   Everything runs on this PC. Nothing is uploaded anywhere.
echo.

REM ------------------------------------------------------------- 1. Python
echo.
echo  ==^> Checking for Python %NEEDS% or newer
call :find_python
if defined PYTHON goto have_python

echo      PharmaLayout is written in Python, and this PC does not have a new
echo      enough version. Python is free, made by the Python Software
echo      Foundation, and installing it changes nothing else on this PC.
echo.
set "REPLY="
set /p "REPLY=    Install Python %NEEDS% now? [y/N] "
if /i not "!REPLY!"=="y" if /i not "!REPLY!"=="yes" (
    echo.
    echo      x Nothing was installed.
    echo.
    echo      To do it yourself: https://www.python.org/downloads/windows/
    echo      Tick "Add python.exe to PATH" during the install,
    echo      then double-click this file again.
    goto stop_fail
)

call :install_python
call :find_python
if defined PYTHON goto have_python

echo.
echo      x Python did not install, or this window cannot see it yet.
echo.
echo      Close this window and double-click the file again. If it still
echo      cannot find it, install by hand from
echo      https://www.python.org/downloads/windows/ and tick
echo      "Add python.exe to PATH".
goto stop_fail

:have_python
for /f "usebackq delims=" %%V in (`"%PYTHON%" -c "import sys; print('Python %%d.%%d.%%d' %% sys.version_info[:3])" 2^>nul`) do set "PYVER=%%V"
echo      + Found !PYVER!

REM -------------------------------------------------- 2. the environment
echo.
echo  ==^> Preparing a private environment for PharmaLayout

REM An environment built by an interpreter that has since been replaced keeps
REM pointing at one that is gone. That is the commonest way this breaks after
REM a Python upgrade, and it looks like a broken program rather than a stale
REM folder, so it is rebuilt rather than reported.
if exist "%VENV%" (
    "%VENV%\Scripts\python.exe" -c "" >nul 2>&1
    if errorlevel 1 (
        echo      The existing environment is stale. Rebuilding it.
        rmdir /s /q "%VENV%"
    )
)

if not exist "%VENV%" (
    echo      First run: this takes a minute or two.
    "%PYTHON%" -m venv "%VENV%"
    if errorlevel 1 (
        echo.
        echo      x Could not create the environment.
        goto stop_fail
    )
)
echo      + Environment ready, inside this folder only.

REM ------------------------------------------------- 3. the package itself
echo.
echo  ==^> Checking PharmaLayout and the libraries it needs

REM Whether every library is importable, not merely recorded as installed.
REM `import pharma_layout` is a version string and nothing else: it succeeds
REM on an environment where pandas never finished downloading, which is how a
REM half-installed machine gets told it is ready and fails minutes later.
"%VENV%\Scripts\pharmalayout.exe" selfcheck >nul 2>&1
if not errorlevel 1 (
    "%VENV%\Scripts\pharmalayout.exe" selfcheck
    echo      + Nothing to install.
    goto start_app
)

echo      Installing PharmaLayout and its libraries: pandas, numpy, scipy,
echo      openpyxl and jsonschema. This needs the internet, once -- after
echo      this it works with the internet switched off.
"%VENV%\Scripts\python.exe" -m ensurepip --upgrade >nul 2>&1
"%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade pip >nul 2>&1
"%VENV%\Scripts\python.exe" -m pip install --quiet -e .
if errorlevel 1 (
    echo.
    echo      x The install did not finish.
    echo.
    echo      The usual cause is no internet connection. Check, then
    echo      double-click this file again.
    goto stop_fail
)

REM pip exiting zero is not the same as every library being usable. This is
REM the last moment it can be caught before a person is looking at a
REM traceback instead of a floor plan.
"%VENV%\Scripts\pharmalayout.exe" selfcheck
if errorlevel 1 (
    echo.
    echo      x The install finished, but not everything works.
    echo.
    echo      Delete the .venv folder beside this file and try again.
    goto stop_fail
)
echo      + Installed.

REM ------------------------------------------------------------- 4. run it
:start_app
echo.
echo  ==^> Starting
echo      Your browser opens in a moment. Leave this window open while you
echo      use it. To stop: close the browser tab, then press Ctrl-C here.
echo.

"%VENV%\Scripts\python.exe" -m pharma_layout.launch
set "STATUS=%ERRORLEVEL%"

echo.
if "%STATUS%"=="0" (
    echo      + PharmaLayout has stopped.
    echo        Your drawings are in Documents\PharmaLayout.
) else (
    echo      x PharmaLayout stopped unexpectedly ^(code %STATUS%^).
    echo        The message above says why.
)
echo.
pause
exit /b %STATUS%

:stop_fail
echo.
pause
exit /b 1


REM ===================================================================
REM  Locating an interpreter new enough to run this.
REM
REM  The `py` launcher is asked first and by version: it is installed to a
REM  directory that is always on PATH, and it knows about interpreters that
REM  are not. A machine with an old python.exe first on PATH and a new one
REM  behind it is otherwise reported as having no Python at all.
REM ===================================================================
:find_python
set "PYTHON="
for %%V in (3.13 3.12) do (
    if not defined PYTHON (
        py -%%V -c "import sys" >nul 2>&1
        if not errorlevel 1 (
            for /f "delims=" %%P in ('py -%%V -c "import sys; print(sys.executable)" 2^>nul') do set "PYTHON=%%P"
        )
    )
)
if defined PYTHON exit /b 0

for %%C in (python.exe python3.exe) do (
    if not defined PYTHON (
        for /f "delims=" %%P in ('where %%C 2^>nul') do (
            if not defined PYTHON (
                "%%P" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
                if not errorlevel 1 set "PYTHON=%%P"
            )
        )
    )
)
if defined PYTHON exit /b 0

REM Installed but not yet on this window's PATH, which is the ordinary state
REM of affairs immediately after installing it.
for %%D in (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%ProgramFiles%\Python313\python.exe"
    "%ProgramFiles%\Python312\python.exe"
) do (
    if not defined PYTHON if exist %%D set "PYTHON=%%~D"
)
exit /b 0


REM ===================================================================
REM  Installing it, having been told to.
REM
REM  winget first: it ships with Windows 10 1809 and later, needs no
REM  administrator rights for a per-user install, and gets the package from
REM  Microsoft's own catalogue. The fallback fetches the official installer
REM  from python.org and runs it in the same per-user, silent mode.
REM ===================================================================
:install_python
where winget >nul 2>&1
if not errorlevel 1 (
    echo.
    echo      Installing through winget. This takes a few minutes.
    winget install --exact --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements --silent
    if not errorlevel 1 exit /b 0
    echo      winget could not do it. Trying the installer from python.org.
)

where curl >nul 2>&1
if errorlevel 1 (
    echo      This version of Windows has no winget and no curl, so there is
    echo      nothing here that can fetch the installer safely.
    echo.
    echo      Download it from https://www.python.org/downloads/windows/
    echo      and tick "Add python.exe to PATH" during the install.
    exit /b 1
)

set "PYSETUP=%TEMP%\pharmalayout-python-setup.exe"
echo.
echo      Downloading the official installer from python.org (about 25 MB).
curl --fail --location --progress-bar --output "%PYSETUP%" "https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe"
if errorlevel 1 (
    echo      The download failed. Check the internet connection.
    exit /b 1
)

echo      Installing for you only -- no administrator password needed.
"%PYSETUP%" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0
set "RC=%ERRORLEVEL%"
del /q "%PYSETUP%" >nul 2>&1
exit /b %RC%
