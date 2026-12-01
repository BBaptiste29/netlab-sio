@echo off
rem Installation de NetLab SIO : double-cliquer sur ce fichier.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
echo.
pause
