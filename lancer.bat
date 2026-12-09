@echo off
title TRANSFER-O-MATIC 3000
cd /d "%~dp0"
call _prep.bat || (pause & exit /b 1)
echo - Lancement...
".venv\Scripts\python.exe" app.py %*
if errorlevel 1 pause
