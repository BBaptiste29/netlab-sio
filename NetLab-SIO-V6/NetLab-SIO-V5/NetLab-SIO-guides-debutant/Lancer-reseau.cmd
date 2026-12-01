@echo off
rem NetLab SIO en mode reseau : accessible aux autres PC de la salle.
rem Le scanner est desactive pour les eleves. Pour l'activer : ajouter --allow-scan ci-dessous.
cd /d "%~dp0"
title NetLab SIO - mode reseau
rem Arrete d'abord une eventuelle instance deja ouverte (evite "port deja utilise").
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0arreter.ps1" -Quiet
where py >nul 2>nul
if not errorlevel 1 (
  py -3 server.py --lan
) else (
  python server.py --lan
)
pause
