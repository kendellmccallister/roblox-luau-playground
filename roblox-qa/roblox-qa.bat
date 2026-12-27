@echo off
setlocal
set "HERE=%~dp0"
set PYTHONUTF8=1
set "PATH=%HERE%.tools\bin;%PATH%"
if exist "%HERE%.venv\Scripts\python.exe" (
  "%HERE%.venv\Scripts\python.exe" "%HERE%cli.py" %*
) else (
  py -3 "%HERE%cli.py" %* 2>nul
  if errorlevel 1 python "%HERE%cli.py" %*
)
