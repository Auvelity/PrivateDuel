@echo off
setlocal
cd /d "%~dp0"
python duel.py host
if errorlevel 1 pause
