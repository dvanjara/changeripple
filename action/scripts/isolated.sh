#!/usr/bin/env bash
# Run a command with no network, no way to become root, and none of the job's variables.
# It stops with an error if the network can still be reached.
set -euo pipefail
exec sudo -n unshare --net -- \
  setpriv --reuid="$(id -u)" --regid="$(id -g)" --init-groups --no-new-privs -- \
  env -i PATH="$PATH" HOME="$HOME" LANG=C.UTF-8 TMPDIR="${RUNNER_TEMP:-/tmp}" \
  bash -c '
    if (exec 3<>/dev/tcp/1.1.1.1/443) 2>/dev/null; then
      echo "Error: the analysis would have network access" >&2
      exit 1
    fi
    exec "$@"
  ' isolated "$@"
