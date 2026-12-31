@echo off
setlocal
cd /d "%~dp0"
py -3 tools\play_lab.py %*
if errorlevel 1 pause
