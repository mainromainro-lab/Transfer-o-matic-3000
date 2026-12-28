#!/bin/bash
# Compile ffmpeg et ffprobe pour la version Mac (puces Apple, M1 et suivantes) -> bin/
# Seulement ce qu'il faut à l'appli : lire toutes les vidéos, sortir des vignettes JPEG.
# Licence LGPL (rien de --enable-gpl). Usage : outils_mac/ffmpeg.sh
set -euo pipefail
VERSION=n8.1.4
ici="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
curl -fL --retry 5 -o "$tmp/src.tar.gz" "https://github.com/FFmpeg/FFmpeg/archive/refs/tags/$VERSION.tar.gz"
mkdir "$tmp/src" && tar -xzf "$tmp/src.tar.gz" -C "$tmp/src" --strip-components 1

commun=(--disable-autodetect --disable-doc --disable-debug --disable-network --disable-ffplay
        --disable-encoders --enable-encoder=mjpeg,mpeg4,pcm_s16le,aac
        --disable-muxers --enable-muxer=image2,image2pipe,mjpeg,mov,mp4,null)
mkdir "$tmp/obj" && cd "$tmp/obj"
if [ "$(uname)" = Darwin ]; then
  export MACOSX_DEPLOYMENT_TARGET=11.0
  "$tmp/src/configure" "${commun[@]}" --arch=arm64 --cc="clang -arch arm64" \
    --enable-videotoolbox --enable-encoder=hevc_videotoolbox > configure.log
  n="$(sysctl -n hw.ncpu)"
else   # essai sous Linux : vérifie que la sélection de modules suffit
  "$tmp/src/configure" "${commun[@]}" > configure.log
  n="$(nproc)"
fi
make -j"$n" ffmpeg ffprobe > make.log 2>&1 || { tail -40 make.log; exit 1; }
mkdir -p "$ici/bin"
cp ffmpeg ffprobe "$ici/bin/"
ls -la "$ici/bin"
rm -rf "$tmp"
