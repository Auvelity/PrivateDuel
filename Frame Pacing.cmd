@echo off
setlocal
cd /d "%~dp0"
python duel.py preview --frames
if errorlevel 1 pause
