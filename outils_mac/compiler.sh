#!/bin/bash
# Fabrique « TRANSFER-O-MATIC 3000.app » (Apple Silicon + Intel) et son zip.
# Il faut un Mac, le Python 3.12 de python.org (universel) et les outils Xcode (xcode-select --install).
set -euo pipefail
cd "$(dirname "$0")/.."
NOM="TRANSFER-O-MATIC 3000"
PY="${PYTHON:-python3}"
"$PY" -m pip install -q -r requirements.txt pyinstaller
[ -x bin/ffmpeg ] && [ -x bin/ffprobe ] || outils_mac/ffmpeg.sh

"$PY" -m PyInstaller --noconfirm --clean --windowed --name "$NOM" \
  --target-arch universal2 --osx-bundle-identifier fr.kriv.transferomatic3000 \
  --icon icone/icone.icns --add-data "ui:ui" \
  --add-binary "bin/ffmpeg:bin" --add-binary "bin/ffprobe:bin" app.py

APP="dist/$NOM.app"
PL="$APP/Contents/Info.plist"
VER="$("$PY" -c 'import re;print(re.search(r"VERSION = \"([\d.]+)", open("core.py", encoding="utf-8").read())[1])')"
mets() { /usr/libexec/PlistBuddy -c "Delete :$1" "$PL" 2>/dev/null || true; /usr/libexec/PlistBuddy -c "Add :$1 string $2" "$PL"; }
mets CFBundleShortVersionString "$VER"
mets CFBundleVersion "$VER"
mets LSMinimumSystemVersion 12.0
mets NSRemovableVolumesUsageDescription "Pour lire tes cartes SD et tes unités DJI. Rien n’y est modifié ni effacé."
mets NSNetworkVolumesUsageDescription "Pour ranger tes rushs sur un disque réseau, si tu en choisis un."
for d in Documents Desktop Downloads; do
  mets "NS${d}FolderUsageDescription" "Pour lire ou ranger tes rushs dans ce dossier, si tu le choisis."
done
# Signature locale (sans compte développeur Apple) : obligatoire pour démarrer sur Apple Silicon.
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
for f in "$APP/Contents/MacOS/$NOM" "$APP"/Contents/Frameworks/bin/ff*; do
  lipo "$f" -verify_arch arm64 x86_64 || { echo "pas universel : $f"; exit 1; }
done
ditto -c -k --keepParent "$APP" TRANSFER-O-MATIC-3000-mac.zip
ls -la TRANSFER-O-MATIC-3000-mac.zip
