@echo off
rem Lance SHW Agent Ary depuis le dossier du projet (version compilee).
cd /d "%~dp0"
if exist "src-tauri\target\release\shw-agent-ary.exe" (
  start "" "src-tauri\target\release\shw-agent-ary.exe"
) else (
  echo Executable introuvable. Compile d'abord : cargo build --release -j 2   ^(dans src-tauri^)
  pause
)
