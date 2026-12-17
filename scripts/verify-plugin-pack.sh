#!/usr/bin/env bash
# Confirm an npm pack tarball contains the README and the Python bridge,
# and does not contain bytecode caches, node_modules, or the local test.
set -euo pipefail
tgz=${1:?usage: verify-plugin-pack.sh <dsh-dream-memory-*.tgz>}
list=$(tar -tzf "$tgz")
printf '%s\n' "$list"
need=(
  package/README.md
  package/package.json
  package/index.js
  package/cordis.patch.yml
  package/python/bridge.py
  package/python/vendor/dream_memory/__init__.py
)
for item in "${need[@]}"; do
  if ! printf '%s\n' "$list" | grep -qx "$item"; then
    echo "missing $item" >&2
    exit 1
  fi
done
if printf '%s\n' "$list" | grep -E '(^|/)__pycache__(/|$)|[.]pyc$|[.]pyo$|(^|/)node_modules/|^package/test/'; then
  echo "package contains caches, node_modules, or tests" >&2
  exit 1
fi
# README must be the user-facing install note, not an empty placeholder.
if ! tar -xOzf "$tgz" package/README.md | grep -q 'dsh plugin'; then
  echo "README.md does not document dsh plugin install" >&2
  exit 1
fi
echo "pack ok: $tgz"
