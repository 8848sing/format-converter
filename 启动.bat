@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Portable launcher: only uses a Python that exists on THIS machine.
rem 1) a bundled runtime next to this file (runtime\python\pythonw.exe) wins
rem 2) otherwise whatever pythonw.exe is on PATH
set "PYW="
if exist "%~dp0runtime\python\pythonw.exe" set "PYW=%~dp0runtime\python\pythonw.exe"
if not defined PYW for %%I in (pythonw.exe) do if not "%%~$PATH:I"=="" set "PYW=%%~$PATH:I"

if not defined PYW (
  echo.
  echo  [!] Python not found on this computer.
  echo      - Install Python 3.11 or 3.12 ^(python.org, check "Add to PATH"^), then run:
  echo            python -m pip install -r requirements.txt
  echo      - Or use the standalone release exe instead, which needs no Python.
  echo.
  pause
  exit /b 1
)

start "" "%PYW%" "%~dp0main.py"