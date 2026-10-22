@echo off
rem D2R Jamella Editor launcher (Windows 10/11).
rem First run: creates a private Python environment in .venv and installs the pinned packages
rem from requirements.txt (needs internet once). Later runs start straight away.
rem It installs nothing system-wide and never touches the game or your saves.
setlocal
cd /d "%~dp0"
title D2R Jamella Editor
set "PY="
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=python"
  )
)
if not defined PY (
  echo.
  echo Python 3.11 or newer was not found.
  echo Install it from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH" in the installer, then run this file again.
  echo ^(The Microsoft Store "python" shortcut does not count - install from python.org.^)
  echo.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating the private Python environment in .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)
rem (re)install when requirements.txt changed since the last install (e.g. after an update)
fc /b requirements.txt ".venv\installed.req" >nul 2>nul
if errorlevel 1 (
  echo Installing the pinned requirements ^(first run or after an update^) ...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --quiet -r requirements.txt
  if errorlevel 1 goto fail
  copy /y requirements.txt ".venv\installed.req" >nul
)
echo Starting D2R Jamella Editor - your browser opens http://127.0.0.1:8765/
echo Keep this window open while you use the editor. Press Ctrl+C here to stop it.
".venv\Scripts\python.exe" -m hero_editor %*
if errorlevel 1 (
  echo.
  echo The editor stopped with an error - see the messages above.
  pause
)
exit /b %errorlevel%
:fail
echo.
echo Setup failed - see the messages above. Check your internet connection for the first run.
pause
exit /b 1
