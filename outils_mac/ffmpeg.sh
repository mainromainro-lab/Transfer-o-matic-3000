#!/bin/bash
# Compile ffmpeg et ffprobe pour la version Mac (Apple Silicon + Intel dans le même fichier) -> bin/
# Seulement ce qu'il faut à l'appli : lire toutes les vidéos, sortir des vignettes JPEG.
# Licence LGPL (rien de --enable-gpl). Usage : outils_mac/ffmpeg.sh [arm64 x86_64]
set -euo pipefail
VERSION=n8.1.4
ici="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
archs=("$@"); [ $# -gt 0 ] || archs=(arm64 x86_64)
curl -fL --retry 5 -o "$tmp/src.tar.gz" "https://github.com/FFmpeg/FFmpeg/archive/refs/tags/$VERSION.tar.gz"
mkdir "$tmp/src" && tar -xzf "$tmp/src.tar.gz" -C "$tmp/src" --strip-components 1

commun=(--disable-autodetect --disable-doc --disable-debug --disable-network --disable-ffplay
        --disable-encoders --enable-encoder=mjpeg,mpeg4,pcm_s16le,aac
        --disable-muxers --enable-muxer=image2,image2pipe,mjpeg,mov,mp4,null)
for a in "${archs[@]}"; do
  mkdir -p "$tmp/$a" && cd "$tmp/$a"
  if [ "$(uname)" = Darwin ]; then
    export MACOSX_DEPLOYMENT_TARGET=12.0
    "$tmp/src/configure" "${commun[@]}" --enable-cross-compile --target-os=darwin --arch="$a" \
      --cc="clang -arch $a" --enable-videotoolbox --enable-encoder=hevc_videotoolbox,h264_videotoolbox > configure.log
    make -j"$(sysctl -n hw.ncpu)" ffmpeg ffprobe > make.log 2>&1 || { tail -40 make.log; exit 1; }
  else   # essai sous Linux : vérifie que la sélection de modules suffit
    "$tmp/src/configure" "${commun[@]}" > configure.log
    make -j"$(nproc)" ffmpeg ffprobe > make.log 2>&1 || { tail -40 make.log; exit 1; }
  fi
done
mkdir -p "$ici/bin"
for t in ffmpeg ffprobe; do
  if [ "$(uname)" = Darwin ]; then
    lipo -create $(for a in "${archs[@]}"; do echo "$tmp/$a/$t"; done) -output "$ici/bin/$t"
  else
    cp "$tmp/${archs[0]}/$t" "$ici/bin/$t"
  fi
done
ls -la "$ici/bin"
rm -rf "$tmp"
