#!/bin/bash
# Lance l'appli compilée telle que les pilotes la reçoivent (dézippée).
set -uo pipefail
capt="$1"; mkdir -p "$capt"; d="$(mktemp -d)"
ditto -x -k TRANSFER-O-MATIC-3000-mac.zip "$d"
app="$d/TRANSFER-O-MATIC 3000.app"; exe="$app/Contents/MacOS/TRANSFER-O-MATIC 3000"
codesign --verify --deep --strict "$app" || exit 1
rate=0
"$app/Contents/Frameworks/bin/ffprobe" -version | head -1 || rate=1
"$exe" > "$d/appli.log" 2>&1 & pid=$!
sleep 20
if kill -0 $pid 2>/dev/null; then echo "OK   appli lancée"; else echo "RATÉ appli fermée toute seule"; rate=1; fi
# une vraie fenêtre est ouverte par ce programme ?
python3 - "$pid" <<'P' || rate=1
import sys, Quartz
w = [x for x in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0)
   if x["kCGWindowOwnerPID"] == int(sys.argv[1]) and x["kCGWindowBounds"]["Width"] > 800]
print("OK   fenêtre" if w else "RATÉ aucune fenêtre", [dict(x["kCGWindowBounds"]) for x in w])
sys.exit(not w)
P
screencapture -x "$capt/9-appli-compilee.png"
kill $pid; wait $pid 2>/dev/null
cat "$d/appli.log"
exit $rate
