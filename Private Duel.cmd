@echo off
setlocal
cd /d "%~dp0"
python duel.py preview
if errorlevel 1 pause
