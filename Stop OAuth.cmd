@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -m tools.auth_service stop
if errorlevel 1 pause
