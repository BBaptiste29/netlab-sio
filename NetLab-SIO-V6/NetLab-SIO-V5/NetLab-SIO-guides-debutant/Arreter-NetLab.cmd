@echo off
rem Arrete NetLab SIO s'il tourne encore (fenetre fermee trop vite, cachee, ou ouvert en double).
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0arreter.ps1"
echo.
pause
