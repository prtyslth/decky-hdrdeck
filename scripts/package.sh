#!/usr/bin/env bash
# Builds the frontend, runs the backend tests and creates an installable zip:
#   out/decky-hdrdeck.zip  (install via Decky > Developer > Install Plugin from ZIP)
set -euo pipefail

cd "$(dirname "$0")/.."
NAME="decky-hdrdeck"
OUT="out"

pnpm install --frozen-lockfile
pnpm build
python3 -m unittest discover -s tests

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/$NAME/dist" "$STAGE/$NAME/py_modules"
cp dist/index.js "$STAGE/$NAME/dist/"
cp main.py plugin.json package.json LICENSE README.md "$STAGE/$NAME/"
# Release builds carry their build number, so the plugin can tell a newer release apart.
if [ -n "${HDRDECK_BUILD:-}" ]; then
  python3 - "$STAGE/$NAME/package.json" "$HDRDECK_BUILD" <<'PY'
import json, sys
path, build = sys.argv[1], sys.argv[2]
with open(path) as fh:
    data = json.load(fh)
data["version"] = f"{data['version']}-build.{build}"
with open(path, "w") as fh:
    json.dump(data, fh, indent=2)
    fh.write("\n")
PY
fi
cp -r py_modules/hdrdeck "$STAGE/$NAME/py_modules/"
find "$STAGE" -name "__pycache__" -type d -prune -exec rm -rf {} +

mkdir -p "$OUT"
rm -f "$OUT/$NAME.zip"
(cd "$STAGE" && zip -qr - "$NAME") > "$OUT/$NAME.zip"
echo "Created $OUT/$NAME.zip"
