@echo off
title TRANSFER-O-MATIC 3000 - compilation
cd /d "%~dp0"
call _prep.bat || (pause & exit /b 1)
echo - Installation de PyInstaller...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q pyinstaller || (pause & exit /b 1)
set "EXTRA="
if exist "bin\ffmpeg.exe" set EXTRA=--add-binary "bin\ffmpeg.exe;bin" --add-binary "bin\ffprobe.exe;bin"
echo - Fabrication de l'executable (1 a 3 minutes)...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name "TRANSFER-O-MATIC 3000" --icon "icone\icone.ico" --add-data "ui;ui" --add-data "icone\icone.ico;icone" %EXTRA% app.py || (pause & exit /b 1)
copy /y "exe.config" "dist\TRANSFER-O-MATIC 3000\TRANSFER-O-MATIC 3000.exe.config" >nul
echo - Creation du zip a envoyer...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\TRANSFER-O-MATIC 3000' -DestinationPath 'dist\TRANSFER-O-MATIC 3000.zip' -Force" >nul 2>nul
echo.
echo ============================================================
echo  Termine. A envoyer : dist\TRANSFER-O-MATIC 3000.zip
echo ============================================================
explorer "dist"
pause
