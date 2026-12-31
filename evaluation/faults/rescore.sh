#!/usr/bin/env bash
# Index again with the current code and score. The faults and test runs stay the same.
# Usage: rescore.sh FOLDER tune|report
set -euo pipefail
cd "$(dirname "$0")/../.."
score() { # name, repository, source folder, number of faults
  local out; out=$(mktemp -d)
  uv run --project backend python evaluation/faults/make.py "$2" "$3" "$4" "$(cygpath -m "$out")" >/dev/null
  cmp "$out/faults.json" "$folder/$1/faults.json"
  cp "$out/index.json" "$folder/$1/index.json"
  rm -r "$out"
  echo "== $1"
  uv run --project backend python evaluation/faults/score.py "$folder/$1" "$folder/$1-runs.json" "$split"
}
folder=$1 split=$2
score demo D:/changeripple-demo/full-stack-fastapi-template backend/app 24
score httpx D:/changeripple-demo/httpx httpx 60
