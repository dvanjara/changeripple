#!/usr/bin/env bash
# Install our own locked packages. Runs before any code from the analysed repository is here.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
uv sync --quiet --locked --no-dev --project "$root/backend" &
python=$!
npm ci --silent --omit=dev --ignore-scripts --no-audit --no-fund --prefix "$root/indexer-ts"
wait "$python"
