@echo off
rem NetLab SIO : une seule appli, accessible a toute la salle (reseau ferme), scanner compris.
cd /d "%~dp0"
title NetLab SIO
rem Arrete d'abord une eventuelle instance deja ouverte (evite "port deja utilise").
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0arreter.ps1" -Quiet
where py >nul 2>nul
if not errorlevel 1 (
  py -3 server.py --lan --allow-scan
) else (
  python server.py --lan --allow-scan
)
pause
