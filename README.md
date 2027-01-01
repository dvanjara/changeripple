# ChangeRipple AI

Shows what a pull request could break before it is merged: the affected code, a regression risk score with its reasons, and the tests to run. Results appear on the pull request itself.

![The interactive map: two changed functions on the left, and the routes and code they affect spreading to the right](docs/images/interactive-map.png)

Each pull request gets one comment, updated on every push, with:
- the risk score and the main reasons for it
- a map of how the change spreads to functions, routes, pages and tests, and a link to an [interactive version](https://dvanjara.github.io/changeripple/)
- the tests to run, strongest first, with the command to run them
- affected code that no test reaches
- warnings about sensitive files and hidden characters
- an explanation by an AI model, if you turn it on

It understands Python and JavaScript/TypeScript, with FastAPI, Express, SQLAlchemy, SQLModel and TanStack Router. It never blocks a merge, and needs no server.

**See it work:** [this pull request](https://github.com/dvanjara/changeripple-demo/pull/1) hides a bug in one small change. The comment leads to the broken page, and the suggested tests catch it.

**Guides:** [set up a repository, with a checklist](docs/setup.md) · [run it on your computer](docs/run-locally.md) · [how it works](docs/how-it-works.md)

**Status:** first release of a proof of concept. [PLAN.md](PLAN.md) has the design and progress.

## Set up

You need a repository on GitHub.com with Actions turned on, and the right to push to its default branch. Run this in the top folder of your repository, in a Bash shell (on Windows, use Git Bash):

```bash
version=v0.1.1
commit=$(git ls-remote https://github.com/dvanjara/changeripple "refs/tags/$version" | cut -f1)
mkdir -p .github/workflows
for file in changeripple.yml changeripple-trigger.yml; do
  curl -fsSL "https://raw.githubusercontent.com/dvanjara/changeripple/$commit/examples/$file" |
    sed "s/@COMMIT/@$commit/" > ".github/workflows/$file"
done
```

If your default branch isn't `main`, change it under `push:` in `changeripple.yml`. Then commit both files to the default branch and push.

That's all. The next pull request that you open or update gets a comment after about a minute. For one that is already open, go to *Actions → ChangeRipple → Run workflow* and enter its number.

The files name a full commit, not a version, so nobody can change what runs in your repository. To update, run the commands again with the new version.

**To remove it,** delete the two workflow files from the default branch. Nothing else is left behind, except the comments and the saved graphs, which GitHub deletes after seven days without use.

### Settings

All are optional, in a file named `.changeripple.yml` on the default branch. A pull request can't change them for itself. There is a [template](examples/changeripple-settings.yml) to copy.

| Setting | Meaning | Example |
|---|---|---|
| `ignore` | Files to leave out of the analysis | `["legacy/**"]` |
| `sensitive_paths` | More files that must never be opened | `["config/private/**"]` |
| `features` | Names for parts of the code | `{billing: ["app/billing/**"]}` |
| `critical_features` | Features that raise the risk score | `[billing]` |
| `aliases` | Import aliases that `tsconfig.json` doesn't have | `{"@/*": "src/*"}` |
| `ai_approved_by`, `ai_exclude` | See [AI explanation](#ai-explanation-optional) | |

### If no comment appears

- Look at the *ChangeRipple* run under *Actions*. Its summary shows the result and the time it took.
- Both workflow files must be on the default branch.
- Drafts are skipped until they are ready for review.
- Right after the setup, closing and reopening a pull request may start nothing, because GitHub still uses its state from before. Push a commit, or use *Run workflow*.
- GitHub may hold runs from new contributors until a maintainer approves them.

## Interactive map

The comment links to an [interactive map](https://dvanjara.github.io/changeripple/) that opens level by level: click an item to see what it affects next, search, or list all affected files.

The map travels inside the link, so nothing is stored, and your browser doesn't send it to the server. It holds names, file paths and line numbers, never source code. It is compressed, not encrypted, so anyone you give the link to can read it. For a private repository, consider setting `map-page: ""` on the publish step, which removes the link, or host `web/` yourself and set its address there.

## AI explanation (optional)

It is off by default. An AI model then explains the result in plain words, in its own section of the comment. It can't change the score, the tests or the check. To turn it on for a repository:

1. Create an OpenRouter key with a daily spending limit, and save it as the repository secret `LLM_API_KEY`.
2. Set the repository variables `LLM_ENABLED` (`true`), `LLM_MODEL` and `LLM_ALLOWED_MODELS`. We chose `openai/gpt-6.1-terra` after [comparing three models](evaluation/results/phase-5.md); it costs about half a cent for each pull request. `LLM_RUN_LIMIT_USD` is optional and defaults to 0.10.
3. On the default branch, add `ai_approved_by: NAME` to `.changeripple.yml`, with the GitHub name of a repository admin who agrees. List files that must never be sent under `ai_exclude`.

The model gets the names of affected code, the reasons for the score, and up to 20,000 characters of the diff. Likely secrets are masked first, and sensitive files are never included. Only hosts that don't store or train on the data are used.

Masking can miss unusual secrets, prompt injection can't be fully prevented, and explanations can be wrong in subtle ways. A developer makes the final decision.

## How it works

```mermaid
flowchart LR
  pr["Pull request"] --> trigger["Trigger<br>no rights"]
  trigger --> analyse["Analyse<br>read only, no network, no secrets"]
  cache[("Saved graph of the<br>default branch")] --> analyse
  analyse --> explain["Explain, optional<br>AI key only, no code"]
  analyse --> publish["Publish<br>may comment, gets no code"]
  explain --> publish
  publish --> comment["Comment and check"]
```

1. **Graph:** it parses both versions of the code, and links functions, classes, routes, pages, database tables and tests. Requests from the frontend are matched to backend routes.
2. **Changes:** it compares the two graphs to find what really changed. Formatting and comments don't count.
3. **Impact:** it follows the links from the change to everything that depends on it. Strength falls with each step and with less certain links.
4. **Score and tests:** fixed rules give the score, and the same links rank the tests. The AI model never changes either.

**Security:** your code is read as data and never run, and sensitive files such as `.env` are never opened. The job that reads code has no secrets, no network access and no write access. The job that posts the result never gets the code. A pull request can stop its own analysis, for example by deleting the trigger file, but can't fake a result.

## How well it works

With small faults injected into two open-source Python projects, the recommended tests included 91% (httpx) and 100% (demo app, only 6 faults) of the tests that failed, while skipping 73% and 91% of the suite. Many recommended tests still pass. See the [full results](evaluation/results/phase-2.md), including where simpler methods do better.

## Limits

- Repositories with more than 25 MB of Python and JavaScript/TypeScript code aren't analysed, and the comment says so. Django (21 MB) took about 3.5 minutes to index. Leave folders out with `ignore` in `.changeripple.yml`.
- The risk score is a rule-based summary, not a probability. In our tests it didn't track how many tests a fault broke.
- Static analysis misses names built at runtime. These are listed as unresolved.
- Git may still handle blocked files inside its own data, and masking can miss unusual secrets in ordinary code.
- For frameworks it doesn't know, such as Django, you get a warning, because some links will be missing.

## Command line

The same analysis works on a local repository. [Run it on your computer](docs/run-locally.md) shows how to install it and test a pull request.

```
uv run --project backend changeripple analyze PATH_TO_REPO --base main --head my-branch
uv run --project backend changeripple index PATH_TO_REPO --out graph.json
uv run --project backend changeripple explain-path PATH_TO_REPO --from NODE_ID --to NODE_ID
```

Add `--format markdown` to see the pull request comment. Add `--coverage FILE` to use a coverage.py JSON report with contexts, or an LCOV file with test names. Only committed code is read.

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
- `examples/`: workflow files and settings to copy
- `evaluation/`: measurement scripts
- `docs/`: the guides, the demo script, and notes on each build phase

## Licence

[MIT](LICENSE)
