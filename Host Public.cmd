@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -u duel.py public
if errorlevel 1 pause
