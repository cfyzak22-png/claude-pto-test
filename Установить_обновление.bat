@echo off
rem Install/update Claude PTO 1.4 from this unpacked package. A verified backup of the current
rem version is made first; nothing is overwritten without it. ASCII only (cmd.exe code page).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_windows.ps1" %*
