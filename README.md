# ChangeRipple AI

Shows what a pull request could break before it is merged: affected code, a regression risk score with reasons, and the tests to run. Results appear on the pull request itself.

**Status:** early development. The project setup is in place; the analysis isn't built yet. See [PLAN.md](PLAN.md) for the design and progress.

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
