# ChangeRipple AI

Shows what a pull request could break before it is merged: affected code, a regression risk score with reasons, and the tests to run. Results appear on the pull request itself.

**Status:** early development. The command line finds what a change affects in Python and JavaScript/TypeScript repositories, and which tests reach it. The risk score, GitHub App and AI explanation aren't built yet. See [PLAN.md](PLAN.md) for the design and progress.

## Use

```
uv run --project backend changeripple analyze PATH_TO_REPO --base main --head my-branch
uv run --project backend changeripple index PATH_TO_REPO --out graph.json
uv run --project backend changeripple explain-path PATH_TO_REPO --from NODE_ID --to NODE_ID
```

Only committed code is read. It is never run, and sensitive files such as `.env` are never opened.

## Limits

- Static analysis misses names built at runtime. These are listed as unresolved.
- Git may still handle blocked files inside its own data, and masking can miss unusual secrets in ordinary code.
- FastAPI, Express, SQLAlchemy, SQLModel and TanStack Router are understood. For other frameworks you get a warning.

## Development

You need [uv](https://docs.astral.sh/uv/) and Node.js 24 or later. uv installs Python 3.14 for you.

```
uv run scripts/dev.py setup
uv run scripts/dev.py lint
uv run scripts/dev.py test
```

`uv run scripts/dev.py check` runs lint and tests together.

- `backend/`: Python package and command line
- `indexer-ts/`: JavaScript and TypeScript indexer
- `evaluation/`: measurement scripts
- `docs/phases/`: notes on each build phase
