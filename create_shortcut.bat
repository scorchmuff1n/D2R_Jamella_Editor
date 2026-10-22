@echo off
rem Optional helper: creates ONE desktop shortcut "D2R Jamella Editor" that starts run.bat
rem with the editor icon. It only writes that .lnk file on your desktop: it installs
rem nothing, changes no settings and does not touch the game or your saves.
rem To undo, delete the shortcut from the desktop.
setlocal
set "HERE=%~dp0"
if not exist "%HERE%run.bat" (
  echo run.bat was not found next to this file.
  pause
  exit /b 1
)
powershell -NoProfile -Command "try { $here = $env:HERE.TrimEnd('\'); $desk = [Environment]::GetFolderPath('Desktop'); $lnk = Join-Path $desk 'D2R Jamella Editor.lnk'; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); $s.TargetPath = Join-Path $here 'run.bat'; $s.WorkingDirectory = $here; $s.IconLocation = (Join-Path $here 'hero_editor\static\favicon.ico') + ',0'; $s.Description = 'D2R Jamella Editor (offline save editor)'; $s.Save(); Write-Host ('Shortcut created: ' + $lnk) } catch { Write-Host ('Could not create the shortcut: ' + $_); exit 1 }"
pause
