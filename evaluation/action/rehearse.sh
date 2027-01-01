#!/usr/bin/env bash
# Rehearse the GitHub action in a container, on a pull request to the demo repo.
# Run inside WSL as root: rehearse.sh PROJECT DEMO_REPO
# It uses the action's own scripts. GitHub's API is replaced by one fixed answer.
set -euo pipefail
if [ "${1:-}" != inside ]; then
  here=$(cd "$(dirname "$0")" && pwd)
  docker build -q -t changeripple-runner - < "$here/runner.Dockerfile" > /dev/null
  # Privileged, because a container can't normally create a network namespace. A runner can.
  exec docker run --rm --privileged --name changeripple-rehearsal \
    -v "$1:/project:ro" -v "$2:/demo:ro" changeripple-runner \
    bash /project/evaluation/action/rehearse.sh inside
fi

export RUNNER_TEMP=$HOME/temp GITHUB_REPOSITORY=owner/demo GITHUB_TOKEN=token-0
export GITHUB_API_URL=http://127.0.0.1:8099 GITHUB_SERVER_URL=file://$HOME/server
export GITHUB_EVENT_PATH=$HOME/event.json GITHUB_OUTPUT=$HOME/outputs
mkdir -p "$RUNNER_TEMP" "$HOME/server/owner" tool
git config --global --add safe.directory '*'
git config --global user.name Rehearsal
git config --global user.email rehearsal@example.com
failed=0
check() { if "${@:2}"; then echo "  ok   $1"; else echo "  FAIL $1"; failed=1; fi; }
timed() { local start=$SECONDS; "${@:2}"; echo "$1: $((SECONDS - start))s"; }

git -C /project ls-files -z -co --exclude-standard | tar -C /project --null -T - -c | tar -x -C tool
timed "install" bash tool/action/scripts/install.sh
tool=$HOME/tool/backend/.venv/bin/changeripple
isolated() { bash tool/action/scripts/isolated.sh "$@"; }

echo "Isolation"
check "a command runs as the same user" [ "$(isolated id -un)" = runner ]
check "no job variables are passed on" [ -z "$(isolated env | grep -i 'github\|token')" ]
check "becoming root is refused" bash -c '! bash tool/action/scripts/isolated.sh sudo -n true 2>/dev/null'
check "the network works outside" bash -c 'exec 3<>/dev/tcp/1.1.1.1/443'
check "the network fails inside" bash -c \
  '! bash tool/action/scripts/isolated.sh bash -c "exec 3<>/dev/tcp/1.1.1.1/443" 2>/dev/null'
sed 's/unshare --net/env/' tool/action/scripts/isolated.sh > open.sh
check "it stops if the network is reachable" bash -c '! bash open.sh true 2>/dev/null'

git clone -q --bare /demo server/owner/demo.git
git clone -q server/owner/demo.git work
base=$(git -C work rev-parse HEAD) branch=$(git -C work branch --show-current)
sed -i '0,/    items_public = \[/s//    count += 0\n    items_public = [/' work/backend/app/api/routes/items.py
git -C work commit -qam "Change the items route"
head=$(git -C work rev-parse HEAD)
git -C work push -q origin HEAD:refs/pull/7/head

mkdir -p api/repos/owner/demo/pulls
cat > api/repos/owner/demo/pulls/7 <<J
{"number": 7, "state": "open", "draft": false, "base": {"ref": "$branch"},
 "head": {"sha": "$head", "repo": {"id": 5}}}
J
python=$HOME/tool/backend/.venv/bin/python
"$python" -m http.server 8099 --bind 127.0.0.1 -d api > /dev/null 2>&1 &
trap 'kill %1' EXIT
sleep 1

step() { # folder, event name, event
  echo "$3" > event.json
  export GITHUB_EVENT_NAME=$2
  timed "  fetch" "$tool" action fetch "$1"
  timed "  run" isolated timeout --kill-after=10 12m "$tool" action run "$1"
  cat "$1/summary.md"
}
echo "Push to $branch"
step "$RUNNER_TEMP/push" push "{\"ref\": \"refs/heads/$branch\"}"
du -h "$RUNNER_TEMP"/push/graphs/*
echo "Pull request without a saved graph"
step "$RUNNER_TEMP/new" workflow_dispatch '{"inputs": {"number": "7"}}'
echo "Pull request with a saved graph"
mkdir -p "$RUNNER_TEMP/saved"
cp -r "$RUNNER_TEMP/push/graphs" "$RUNNER_TEMP/saved/"
step "$RUNNER_TEMP/saved" workflow_dispatch '{"inputs": {"number": "7"}}'
"$tool" analyze work --base "$base" --head "$head" --format json > cli.json

echo "Results"
check "with and without a saved graph are identical" cmp "$RUNNER_TEMP/new/result.json" "$RUNNER_TEMP/saved/result.json"
check "the action and the command line are identical" "$python" -c '
import json, sys
a, b = (json.load(open(p)) for p in sys.argv[1:])
sys.exit(a["analysis"] != b or len(b["tests"]) < 5)' "$RUNNER_TEMP/new/result.json" cli.json
check "a run that takes too long is stopped" bash -c \
  'bash tool/action/scripts/isolated.sh timeout --kill-after=10 1 sleep 30; [ $? = 124 ]'
check "the summary names no code" bash -c '! grep -qE "items|backend|\.py" "$RUNNER_TEMP"/*/summary.md'
check "the token was not saved" bash -c '! grep -rqs token-0 "$RUNNER_TEMP"'
du -h "$RUNNER_TEMP/new/result.json"
exit $failed
