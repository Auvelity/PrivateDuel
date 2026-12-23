@echo off
setlocal
cd /d "%~dp0"
python duel.py preview --frames-fullscreen
if errorlevel 1 pause
