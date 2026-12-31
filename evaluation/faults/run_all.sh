#!/usr/bin/env bash
# Run both real test suites once per fault. Run inside WSL as root, after make.py.
# Usage: run_all.sh FOLDER   with FOLDER/httpx and FOLDER/demo from make.py
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d /srv/demo/faults-XXXX)
trap 'rm -rf "$work"' EXIT
for name in httpx demo; do
  cp -r "$1/$name" "$work/$name"
  python3 "$here/run.py" "$name" "$work/$name" "$work/$name.json"
  cp "$work/$name.json" "$1/$name-runs.json"
done
