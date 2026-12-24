@echo off
setlocal
title Kept
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo Python was not found. Install Python 3.11 or newer, then run this file again.
    pause
    exit /b 1
  )
  set "PY=py -3"
)

if not exist ".venv\Scripts\python.exe" (
  echo Preparing Kept for first use, one moment ...
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
)

.\.venv\Scripts\python.exe -c "import fastapi, uvicorn" >nul 2>nul
if errorlevel 1 (
  echo Installing Kept dependencies, one moment ...
  .\.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check -r requirements.txt
  if errorlevel 1 goto :fail
)

.\.venv\Scripts\python.exe launch.py
if errorlevel 1 (
  echo.
  echo Kept could not start. The message above says why.
  pause
  exit /b 1
)
exit /b 0

:fail
echo.
echo Setup failed. Check that Python 3.11 or newer is installed and try again.
pause
exit /b 1
