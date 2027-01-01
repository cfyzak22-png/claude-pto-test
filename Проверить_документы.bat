@echo off
rem Claude PTO 1.4 P1-MVP.2: window for checking an object folder (double click).
rem ASCII only: cmd.exe reads .bat files in the OEM code page, Cyrillic text here breaks the commands.
setlocal
set "HERE=%~dp0"
set "PY=%HERE%..\Claude_PTO_1.4_env\Scripts\pythonw.exe"
if not exist "%PY%" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%tools\env_missing.ps1"
  exit /b 2
)
cd /d "%HERE%"
start "" "%PY%" -I -B "%HERE%pto_reader\gui.py"
endlocal
