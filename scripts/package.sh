#!/usr/bin/env bash
# Builds the frontend, runs the backend tests and creates an installable zip:
#   out/decky-reshade-renodx.zip  (install via Decky > Developer > Install Plugin from ZIP)
set -euo pipefail

cd "$(dirname "$0")/.."
NAME="decky-reshade-renodx"
OUT="out"

pnpm install --frozen-lockfile
pnpm build
python3 -m unittest discover -s tests

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/$NAME/dist" "$STAGE/$NAME/py_modules"
cp dist/index.js "$STAGE/$NAME/dist/"
cp main.py plugin.json package.json LICENSE README.md "$STAGE/$NAME/"
cp -r py_modules/rdxdeck "$STAGE/$NAME/py_modules/"
find "$STAGE" -name "__pycache__" -type d -prune -exec rm -rf {} +

mkdir -p "$OUT"
rm -f "$OUT/$NAME.zip"
(cd "$STAGE" && zip -qr - "$NAME") > "$OUT/$NAME.zip"
echo "Created $OUT/$NAME.zip"
