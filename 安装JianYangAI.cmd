@echo off
setlocal
set "APP_SRC=%~dp0src"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%APP_SRC%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~d0\ProgramData\anaconda3\python.exe"
if not exist "%PY%" (
  set "PY="
  for %%I in (python.exe) do set "PY=%%~$PATH:I"
)
if not defined PY (
  echo Install Python 3.10+ and dependencies first. See README.md for setup.
  pause
  exit /b 1
)
for %%I in ("%PY%") do set "PYDIR=%%~dpI"
if exist "%PYDIR%Library\bin" set "PATH=%PYDIR%;%PYDIR%Library\bin;%PYDIR%Scripts;%PATH%"
"%PY%" -B -E "%APP_SRC%\tools\install_jianyang.py" %*
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" echo Ready. Select JianYangAI in the assistant.
pause
exit /b %RESULT%
