#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 scripts/github_sync.py
export ROOT="$ROOT"
bash scripts/build_all.sh
