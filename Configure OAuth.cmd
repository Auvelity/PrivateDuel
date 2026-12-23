@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -m tools.official_auth --setup
if errorlevel 1 pause
