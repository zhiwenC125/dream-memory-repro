#!/usr/bin/env bash
# Copy dream_memory/ into the plugin so the installable package is self-contained.
# Run this from anywhere. CI rejects a plugin whose copy has drifted.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
src="$root/dream_memory"
dst="$root/plugins/dsh-dream-memory/python/vendor/dream_memory"
rm -rf "$dst"
mkdir -p "$dst"
cp -a "$src/." "$dst/"
find "$dst" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$dst" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
echo "synced $src -> $dst"
