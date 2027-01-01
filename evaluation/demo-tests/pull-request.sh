#!/usr/bin/env bash
# Run the test commands that a ChangeRipple comment suggests, exactly as printed, once with the
# code of the base branch and once with the pull request's. Run inside WSL as root:
#   pull-request.sh DEMO_REPO BASE HEAD COMMENT_FILE [FOLDER]   (only the commands for FOLDER)
# Needs the images and the copy of the demo app that run.sh uses. Changed files under
# backend/app are laid over the image, so nothing is built again.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$1 base=$2 head=$3 comment=$4 only=${5:-}
git config --global --get-all safe.directory | grep -qxF "$repo" || export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="$repo"
# "folder<TAB>command" for each command in the comment
mapfile -t commands < <(tr -d '\r' < "$comment" | awk '/^Run in `/ {split($0, a, "`"); folder=a[2]} /^```sh$/ {p=1; next} /^```$/ {p=0} p {print folder "\t" $0}')
changed=$(git -C "$repo" diff --name-only "$base" "$head" -- backend/app)
cd /srv/demo/template

side() { # name, ref
  local name=$1 ref=$2 files=/srv/demo/pr-$1 mounts=() log=/srv/demo/pr-$1.log file item
  rm -rf "$files"; mkdir -p "$files"; : > "$log"
  for file in $changed; do
    mkdir -p "$files/$(dirname "$file")"
    git -C "$repo" show "$ref:$file" > "$files/$file"
    mounts+=("      - $files/$file:/app/$file:ro")
  done
  { echo "services:"; echo "  backend:"; echo "    volumes:"; echo "      - ./backend/tests:/app/backend/tests:ro"; printf '%s\n' "${mounts[@]}"; echo "  playwright: { image: template-playwright }"; } > "$files/mounts.yml"
  local dc="docker compose -p pr-$name -f compose.yml -f compose.override.yml -f $here/no-ports.yml -f $files/mounts.yml"
  $dc up -d --wait db mailpit >> "$log" 2>&1
  for item in "${commands[@]}"; do
    local folder=${item%%$'\t'*} command=${item#*$'\t'} service=backend
    [ -z "$only" ] || [ "$folder" = "$only" ] || continue
    [ "$folder" = frontend ] && service=playwright
    echo "--- $command" >> "$log"
    # The backend's tests delete all users when they finish.
    $dc run --rm -T backend bash scripts/prestart.sh < /dev/null >> "$log" 2>&1
    $dc run --rm -T -w "/app/$folder" "$service" bash -c "$command" < /dev/null >> "$log" 2>&1
    echo "$name, in $folder: exit $?"
  done
  $dc down -v --remove-orphans >> "$log" 2>&1
}
side base "$base" & side change "$head" & wait
for name in base change; do
  echo "=== $name"
  sed 's/\x1b\[[0-9;]*m//g' "/srv/demo/pr-$name.log" | grep -E '^--- |^(FAILED|ERROR) |^=.*(passed|failed|error)|^ +[0-9]+ (passed|failed|flaky)|^ +\[.*›'
done
echo "containers left: $(docker ps -aq | wc -l)"
