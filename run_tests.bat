@echo off
rem Runs the test suite in the same .venv (installs pytest on first use).
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call run.bat --help >nul
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-dev.txt || exit /b 1
".venv\Scripts\python.exe" -m pytest -v tests
