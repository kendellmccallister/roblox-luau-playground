@echo off
setlocal
cd /d "%~dp0"
call "%~dp0roblox-qa\roblox-qa.bat" gui %*
