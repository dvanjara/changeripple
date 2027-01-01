# ChangeRipple AI

Shows what a pull request could break before it is merged: affected code, a regression risk score with reasons, and the tests to run. Results appear on the pull request itself.

**Status:** early development. The command line finds what a change affects in Python and JavaScript/TypeScript repositories, scores the risk with reasons, and ranks the tests to run. A GitHub action does the same on pull requests and posts a comment and a check. An AI model can explain the result, if you turn it on. See [PLAN.md](PLAN.md) for the design and progress.

## Use

```
uv run --project backend changeripple analyze PATH_TO_REPO --base main --head my-branch
uv run --project backend changeripple index PATH_TO_REPO --out graph.json
uv run --project backend changeripple explain-path PATH_TO_REPO --from NODE_ID --to NODE_ID
```

Add `--format markdown` to see the pull request comment. Add `--coverage FILE` to use a coverage.py JSON report with contexts, or an LCOV file with test names.

Only committed code is read. It is never run, and sensitive files such as `.env` are never opened.

## Use on GitHub

Copy the two files in [examples/](examples/) to `.github/workflows/` and pin the action to a full commit. No server is needed. Each pull request then gets one comment, updated on every push, and a check that never blocks a merge.

- The analysis job can only read, has no secrets, and runs without network access. A separate job posts the result and never gets your code.
- You also get a warning about hidden characters that can disguise what code does.
- A pull request can stop its own analysis, for example by deleting the trigger file, but can't fake a result.
- GitHub may hold runs from new fork contributors until a maintainer approves them.

## Interactive map

The comment links to an [interactive map](https://dvanjara.github.io/changeripple/) that opens level by level: click an item to see what it affects next, search, or list all affected files.

The map travels inside the link, so nothing is stored, and your browser doesn't send it to the server. It holds names, file paths and line numbers, never source code. It is compressed, not encrypted, so anyone you give the link to can read it. For a private repository, consider setting `map-page: ""` on the publish step, which removes the link, or host `web/` yourself and set its address there.

## How well it works

With small faults injected into two open-source Python projects, the recommended tests included 91% (httpx) and 100% (demo app, only 6 faults) of the tests that failed, while skipping 73% and 91% of the suite. Many recommended tests still pass. See the [full results](evaluation/results/phase-2.md), including where simpler methods do better.

## AI explanation (optional)

It is off by default. An AI model then explains the result in plain words, in its own section of the comment. It can't change the score, the tests or the check. To turn it on for a repository:

1. Create an OpenRouter key with a daily spending limit, and save it as the repository secret `LLM_API_KEY`.
2. Set the repository variables `LLM_ENABLED` (`true`), `LLM_MODEL` and `LLM_ALLOWED_MODELS`. We chose `openai/gpt-6.1-terra` after [comparing three models](evaluation/results/phase-5.md); it costs about half a cent for each pull request. `LLM_RUN_LIMIT_USD` is optional and defaults to 0.10.
3. On the default branch, add `ai_approved_by: NAME` to `.changeripple.yml`, with the GitHub name of a repository admin who agrees. List files that must never be sent under `ai_exclude`.

The model gets the names of affected code, the reasons for the score, and up to 20,000 characters of the diff. Likely secrets are masked first, and sensitive files are never included. Only hosts that don't store or train on the data are used.

Masking can miss unusual secrets, prompt injection can't be fully prevented, and explanations can be wrong in subtle ways. A developer makes the final decision.

## Limits

- Repositories with more than 25 MB of Python and JavaScript/TypeScript code aren't analysed, and the comment says so. Django (21 MB) took about 3.5 minutes to index. Leave folders out with `ignore` in `.changeripple.yml`.
- The risk score is a rule-based summary, not a probability. In our tests it didn't track how many tests a fault broke.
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
- `web/`: the interactive map, a static page without a build step
- `action/`: the GitHub action
- `examples/`: workflow files to copy
- `evaluation/`: measurement scripts
- `docs/phases/`: notes on each build phase

## Licence

[MIT](LICENSE)
