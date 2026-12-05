#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(python3 -c 'import json; print(json.load(open("'"$ROOT"'/manifest.json"))["version"])')"
OUT_DIR="$ROOT/dist"
OUT_FILE="$OUT_DIR/scryfield-${VERSION}.mcpb"

mkdir -p "$OUT_DIR"
rm -f "$OUT_FILE"

npx -y @anthropic-ai/mcpb validate "$ROOT/manifest.json"
npx -y @anthropic-ai/mcpb pack "$ROOT" "$OUT_FILE"
npx -y @anthropic-ai/mcpb info "$OUT_FILE"
echo "Built release bundle: $OUT_FILE"
