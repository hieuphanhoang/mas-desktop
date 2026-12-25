#!/usr/bin/env bash
# Rebuilds the engine copy this spike runs on. Usage: bash setup.sh <mas checkout> [commit]
set -euo pipefail
mas="$1"; commit="${2:-80c7c61}"
cd "$(dirname "$0")"
rm -rf engine && mkdir engine
git -C "$mas" archive "$commit" backend docs/contract frontend | tar -x -C engine
cp -r "$mas/frontend/dist" engine/frontend/dist
patch -p1 -d engine < engine.patch
uv sync --project engine/backend --frozen --no-dev --python 3.12
