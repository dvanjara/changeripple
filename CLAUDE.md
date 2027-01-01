# ChangeRipple AI

Predicts the regression risk of a GitHub pull request before merge. `PLAN.md` is the source of truth: read the section for the current phase before coding, and follow its rules in sections 2, 19 and 20.

## Commands

- `uv run scripts/dev.py setup` installs locked packages
- `uv run scripts/dev.py check` runs all linters and tests; `lint`, `test` and `format` run one part
- `uv run --project backend changeripple analyze REPO --base main --head BRANCH` analyses a change; `index` and `explain-path` help with debugging
- `uv run --project backend python evaluation/check_demo.py D:/changeripple-demo/full-stack-fastapi-template` checks real changes on the demo repo
- `evaluation/results/phase-2.md` has the measured results and how to repeat them. Tune only on the `tune` set, never on `report`
- `evaluation/action/rehearse.sh /mnt/d/regression /mnt/d/changeripple-demo/full-stack-fastapi-template`, inside WSL, rehearses the GitHub action in a container
- `evaluation/demo-tests/pull-request.sh`, inside WSL, runs the test commands from a comment with and without the change. `docs/demo.md` is the demo script, for `dvanjara/changeripple-demo`, pull request 1
- `docs/setup.md`, `docs/run-locally.md` and `docs/how-it-works.md` are the user guides. Update them when settings, commands, weights or limits change
- `evaluation/compare_models.py` compares live AI models. It costs money with `--go`: ask first. `evaluation/ai_safety/` has the fixed safety set
- `backend/tests/samples/` holds the expected comments. After a wanted change, delete a sample, run its test to write it again, and read it
- `web/` is the interactive map, hosted on GitHub Pages from `main`. Serve it with `python -m http.server`; its tests are in `indexer-ts/tests/web-map.test.js`. Old comments keep their links, so it must keep reading older link formats
- One Python test: `uv run --project backend pytest backend/tests/test_cli.py -k name`
- One TypeScript test: `npx vitest run tests/document.test.ts` in `indexer-ts/`

## Working rules

- Build phases in order. Close each one with the `finish-phase` skill; notes go in `docs/phases/`.
- Scores, graph and test ranking are deterministic. The LLM never changes them.
- Never run code, installs or config from an analysed repository in the product, and never open its sensitive files.
- Add packages with `uv add` or `npm install --save-exact`, and commit the lock files.
- Keep `typescript` at 6.0.x. Version 7 doesn't expose the compiler API we use.
- All text taken from analysed code goes through `core/masking.py`; all repo files are read from a `work_copy`.
- Ask before pushing, publishing, spending money or changing scope.

## Environment

- Windows 10, 4 threads and 12 GB of RAM: run at most three heavy processes at once.
- The demo repo is cloned at `D:\changeripple-demo\full-stack-fastapi-template`, outside this project. Treat it as read-only.
- Docker Engine runs inside WSL (`wsl -d Ubuntu-26.04 -u root`). A disposable demo copy is in `/srv/demo/template`; `evaluation/demo-tests/run.sh` runs its tests.
