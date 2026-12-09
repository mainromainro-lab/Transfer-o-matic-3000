@echo off
rem Prepare l'environnement Python et ffmpeg (appele par lancer.bat et compiler.bat)
cd /d "%~dp0"
set "PY="
for %%V in (3.13 3.12 3.11 3.10) do if not defined PY ( py -%%V -c "1" >nul 2>nul && set "PY=py -%%V" )
if not defined PY ( where py >nul 2>nul && set "PY=py -3" )
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
  echo [ERREUR] Python introuvable. Installe Python 3.12 depuis python.org en cochant "Add python.exe to PATH".
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo - Creation de l'environnement Python...
  %PY% -m venv .venv || exit /b 1
)
echo - Installation des modules (pywebview)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || exit /b 1
if exist "bin\ffmpeg.exe" if exist "bin\ffprobe.exe" goto :ok
echo - Telechargement de ffmpeg (vignettes + heure des videos, ~90 Mo)...
if not exist bin mkdir bin
curl -L --fail -o "%TEMP%\tom_ffmpeg.zip" "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" || goto :noff
if exist "%TEMP%\tom_ffmpeg" rmdir /s /q "%TEMP%\tom_ffmpeg"
mkdir "%TEMP%\tom_ffmpeg"
tar -xf "%TEMP%\tom_ffmpeg.zip" -C "%TEMP%\tom_ffmpeg" || goto :noff
for /r "%TEMP%\tom_ffmpeg" %%F in (ffmpeg*.exe ffprobe*.exe) do copy /y "%%F" bin\ >nul
del "%TEMP%\tom_ffmpeg.zip" >nul 2>nul
rmdir /s /q "%TEMP%\tom_ffmpeg" >nul 2>nul
if exist "bin\ffmpeg.exe" goto :ok
:noff
echo [ATTENTION] ffmpeg n'a pas pu etre telecharge. L'appli marche quand meme,
echo             mais sans vignettes et avec l'heure lue sur la date des fichiers.
:ok
exit /b 0
