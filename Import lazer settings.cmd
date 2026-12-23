@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -u duel.py import-settings
pause
