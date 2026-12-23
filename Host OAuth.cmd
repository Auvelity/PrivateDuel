@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
python -X utf8 -u -m tools.auth_service host
if errorlevel 1 pause
