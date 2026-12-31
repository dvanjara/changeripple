#!/usr/bin/env bash
# Run the demo repo's own backend and browser tests in containers, each with its own database.
# Run inside WSL as root. Expects a disposable copy of the repo in /srv/demo/template with
# built images (docker compose build backend playwright). Logs go to /srv/demo/*.log.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd /srv/demo/template
F="-f compose.yml -f compose.override.yml -f $here/no-ports.yml"
suite() { # name, project, service command...
  local name=$1 project=$2; shift 2
  local dc="docker compose -p $project $F" start=$SECONDS code
  { $dc up -d --wait db mailpit && $dc run --rm -T backend bash scripts/prestart.sh </dev/null && $dc run --rm -T "$@" </dev/null; } > "/srv/demo/$name.log" 2>&1
  code=$?
  $dc down -v --remove-orphans >> "/srv/demo/$name.log" 2>&1
  echo "$name: exit $code in $((SECONDS-start))s"
  return $code
}
suite pytest demo-pytest -v ./backend/tests:/app/backend/tests:ro backend bash scripts/tests-start.sh & a=$!
suite playwright template playwright bunx playwright test --reporter=line & b=$!
wait $a; ra=$?; wait $b; rb=$?
echo "=== pytest"; grep -vE '^(app|tests)/.*(100%)' /srv/demo/pytest.log | grep -E 'passed|failed|error|TOTAL' | tail -15
echo "=== playwright"; grep -E '^\s+[0-9]+ (passed|failed|flaky|skipped|did not run)|Error' /srv/demo/playwright.log | tail -20
[ $ra = 0 ] || tail -30 /srv/demo/pytest.log
[ $rb = 0 ] || tail -40 /srv/demo/playwright.log
echo "containers left: $(docker ps -aq | wc -l), volumes left: $(docker volume ls -q | wc -l)"
free -m | sed -n 2,3p; exit $((ra+rb))
