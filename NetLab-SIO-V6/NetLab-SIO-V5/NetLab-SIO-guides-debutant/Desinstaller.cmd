@echo off
rem Desinstallation de NetLab SIO (raccourcis, regle pare-feu, dossier installe).
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall -Destination "%~dp0."
echo.
pause
