#!/usr/bin/env bash
# Fail when plugins/dsh-dream-memory/python/vendor/dream_memory differs from dream_memory/.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
src="$root/dream_memory"
dst="$root/plugins/dsh-dream-memory/python/vendor/dream_memory"
if ! diff -rq --exclude '__pycache__' --exclude '*.pyc' --exclude '*.pyo' "$src" "$dst"; then
  echo "vendored dream_memory does not match dream_memory/. Run: bash scripts/sync-plugin-vendor.sh" >&2
  exit 1
fi
echo "vendored dream_memory matches the repository package"
