# Phase 0: setup

**Status:** done
**Date:** 31 Dec 2026

## What was built

- Python 3.14.11 and uv 0.14.0 installed on the machine.
- `backend/`: Python package with a minimal `changeripple version` command. `indexer-ts/`: Node package with TypeScript 6.0.3 and the empty shared document.
- WSL 3.0.1 with Ubuntu 26.04 in `D:\wsl`, Docker Engine 29.10.2 and Compose 5.8.1. `%USERPROFILE%\.wslconfig` limits WSL to 6 GB of memory and 3 threads.
- `scripts/dev.py`: one command each for setup, format, lint and test. Independent steps run in parallel.
- CI workflow for GitHub Actions, with actions pinned to commit hashes and read-only permissions.
- Claude Code setup: `CLAUDE.md`, project permissions, a hook that formats edited Python files, and the `finish-phase` skill.

Only folders that have content exist so far. Later phases add the others from PLAN.md section 5.

## Acceptance checks

- One command each runs lint and tests, and both pass locally: **passed.** `uv run scripts/dev.py check` ran 5 lint steps, 2 Python tests and 2 TypeScript tests. A deliberately broken file made it fail with exit code 1.
- CI confirmed: **not run.** It needs the user's approval to push to GitHub, due by Phase 4.

## Demo repo: `fastapi/full-stack-fastapi-template`

Checked at commit `7578e890`, MIT licence. Cloned to `D:\changeripple-demo\`, outside this project.

- Tree-sitter and Jedi handle its Python 3.14 code: **passed.** Result of `evaluation/check_parsers.py` is recorded below.
- Its tests run in a container: **passed**, twice. All 58 backend tests and 62 browser tests passed, in about 3.5 minutes with both suites side by side. Run by `evaluation/demo-tests/run.sh`.

Result, the same in three runs: 43 of 43 files checked, 455 of 456 internal references resolved.

The unresolved name, `SQLModel` in `backend/app/alembic/env.py`, is imported through `app.models` but defined in an outside package, so this is correct. The check covers names imported from the repo's own packages, not method calls on objects. Phase 1 measures those.

## Findings for Phase 2

- The demo's backend image doesn't contain its `tests` folder, so the runner mounts it read-only.
- The backend tests delete all users at the end, so suites that run at the same time need separate databases. The runner uses one Compose project for each.
- Building the images the first time took most of 10 minutes, mainly the browser download. Later runs reuse them.

## Findings for Phase 1

- **Jedi's disk cache isn't safe to share between processes.** Parallel runs failed with `EOFError` in 3 of 18 cases with a shared cache, and 0 of 18 with one cache per process. Give each worker process its own cache directory.
- The demo repo commits `.env` and `frontend/.env`, which makes it a good real test for the block list.
- Its generated client is in `frontend/src/client/`, with calls in `sdk.gen.ts`. It also has a `routeTree.gen.ts` that links TanStack pages.
