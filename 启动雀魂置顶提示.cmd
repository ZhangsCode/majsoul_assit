@echo off
setlocal
set "RILAB=%~dp0RiichiLab"
set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%RILAB%\.venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~d0\ProgramData\anaconda3\pythonw.exe"
if not exist "%PYW%" (
  set "PYW="
  for %%I in (pythonw.exe) do set "PYW=%%~$PATH:I"
)
if not defined PYW (
  echo Python 3.10+ and Node.js 22+ are required. See README.md for setup.
  pause
  exit /b 1
)
for %%I in ("%PYW%") do set "PYDIR=%%~dpI"
if exist "%PYDIR%Library\bin" set "PATH=%PYDIR%;%PYDIR%Library\bin;%PYDIR%Scripts;%PATH%"
if exist "%~d0\Program Files\nodejs\node.exe" set "PATH=%PATH%;%~d0\Program Files\nodejs"
start "" /D "%RILAB%" "%PYW%" -B -E "%RILAB%\overlay.py" %*
