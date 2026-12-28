#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
STAGE_DIR="$SCRIPT_DIR/.build_stage"

echo "=== Preparando proyecto Android de NoteHurts ==="
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"

cp "$SCRIPT_DIR/main.py" "$STAGE_DIR/"
cp "$SCRIPT_DIR/drawing_canvas.py" "$STAGE_DIR/"
cp "$SCRIPT_DIR/buildozer.spec" "$STAGE_DIR/"
cp -r "$ROOT_DIR/shared" "$STAGE_DIR/shared"
cp -r "$ROOT_DIR/client_core" "$STAGE_DIR/client_core"

cd "$STAGE_DIR"
buildozer android debug

mkdir -p "$SCRIPT_DIR/bin"
cp "$STAGE_DIR/bin/"*.apk "$SCRIPT_DIR/bin/"
echo "=== APK generado en: $SCRIPT_DIR/bin/ ==="
ls -lh "$SCRIPT_DIR/bin/"
