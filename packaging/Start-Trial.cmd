@echo off
setlocal
if not defined LOCALAPPDATA exit /b 1
start "" "%~dp0LeisureLog.exe" --data-dir "%LOCALAPPDATA%\LeisureLog-Trial-0.5-a2"
