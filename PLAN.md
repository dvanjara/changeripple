# ChangeRipple AI: phase-wise build plan

This file is self-contained: a coding agent should be able to build the solution from it alone.

## Progress

Details for each phase are in `docs/phases/`.

- Phase 0, setup: **Done** on 31 Dec 2026. CI first passed on GitHub the same day.
- Phase 1, indexer and blast radius CLI: **Done** on 31 Dec 2026. `--coverage` moves to Phase 2 and `--format markdown` to Phase 4, as planned there.
- Phase 2, risk, tests and measurement: **Done** on 31 Dec 2026, with `encode/httpx` as the second repo. The risk score isn't shown to predict damage. Results are in `evaluation/results/phase-2.md`.
- Phase 3, analysis on GitHub Actions: **Done** on 31 Dec 2026, proven with three real pull requests, one of them from a fork.
- Phase 4, results on the pull request: **Done** on 31 Dec 2026, proven on the same three pull requests.
- Phase 5, AI explanation: **Done** on 31 Dec 2026, with `openai/gpt-6.1-terra` as the default model, proven on the same three pull requests.
- Phase 6, rich PR report: **Done** on 31 Dec 2026, proven on the same three pull requests and checked by the user.
- Phase 6A, interactive impact map: **Done** on 31 Dec 2026, live at https://dvanjara.github.io/changeripple/ and checked by the user.
- Phase 7, hardening, release and demo: **Open**. Hardening, release v0.1.0, the install and removal test, the README and the live demo are done. Still missing: the AI explanation in the demo, and the backup video, which both need the user. Phases 3 and 4 were redesigned on 31 Dec 2026 to run on GitHub Actions instead of a Docker service.

## 1. Goal and scope

**Problem:** developers test only what they changed. Hidden dependencies then cause regressions that surface late, in QA or production.

**Product:** when a GitHub pull request opens or changes, ChangeRipple AI posts, before merge:
- the blast radius: affected functions, routes, features and modules
- a regression risk score with its reasons
- the most relevant tests to run, and impacted code with no test
- a plain-language AI explanation
- diagrams that show how the change spreads

The pull request holds the whole result. An optional web page (Phase 6A) shows the same impact map interactively. There is no dashboard.

**In scope:** Python and JavaScript/TypeScript, one repository at a time, GitHub.com, advisory results.

**Out of scope for the POC:** a dashboard or any web UI besides the Phase 6A page, other languages, cross-repository graphs, GitLab/Bitbucket, blocking merges, running the target repo's tests, training an ML model. Keep the interfaces open for these, but don't build them.

**Minimum first release:** Phases 0 to 6A, plus the README and demo from Phase 7. The AI explanation must be visible in the demo.

## 2. Rules for the coding agent

1. Build phases in order. Don't start a phase until the previous phase's acceptance checks pass.
2. The graph, risk score and test ranking are deterministic. The LLM never creates or changes them.
3. Every reported impact must carry its path through the graph, with file and line.
4. Record unresolved references and show them. Never drop them silently.
5. Never execute code from an analysed repository in the product: no installs, builds, tests or config files.
6. Treat repository content, PR text and LLM output as untrusted input.
7. Never commit, log or print secrets. Keep `.env` in `.gitignore` and maintain `.env.example`.
8. Check library and API usage against current official docs, and pin versions in lock files.
9. Write tests with each feature. Report failures and skipped steps honestly.
10. Ask the user before creating accounts, spending money, publishing anything or changing scope.
11. Never open sensitive files in an analysed repository. Follow section 20 in every phase.

## 3. Architecture

ChangeRipple AI runs as GitHub Actions workflows in the repository it analyses. There is no server, queue or database.

1. **Integration:** two small workflow files in the analysed repo call our action, pinned to a commit.
2. **Processing:** a job on a GitHub-hosted Linux runner fetches the code and analyses it.
3. **Code analysis:** language indexers emit nodes and edges in one shared JSON format.
4. **Graph:** compressed JSON, kept in the GitHub Actions cache per commit. Traversal runs in Python in one module, used by both CLI and action.
5. **Intelligence:** change detection, blast radius, risk score, test ranking.
6. **AI:** provider-neutral explanation layer.
7. **Presentation:** PR comment with Mermaid diagrams, and a GitHub check for the longer details.

**PR flow:** PR event → trigger workflow → analysis job (fetch, index, compare, traverse, score, rank tests) → AI job → publish job (build report, comment, check).

## 4. Tech stack

- Backend: Python 3.14 (the demo repo requires 3.14 or later), Pydantic, Typer for the CLI, `uv` for packages
- Automation: GitHub Actions on GitHub-hosted runners
- Python indexer: Tree-sitter for structure, Jedi for resolving names
- JS/TS indexer: Node.js helper using the TypeScript compiler API. Pin TypeScript 6.0.x. Do not use 7.x: its main package entry no longer exposes this API (checked 28 Dec 2026)
- Storage: the GitHub Actions cache for graphs, and short-lived workflow artifacts to pass results between jobs. No database
- Diagrams: Mermaid, drawn by GitHub inside the comment
- Interactive map: one static page on GitHub Pages, in plain HTML, CSS and JavaScript with no build step or outside requests
- Tests: pytest, and Vitest for the JS/TS indexer
- Tooling: Ruff, mypy, ESLint. Docker is used only for our own evaluation, never by the product

## 5. Repository layout

```
D:\regression\
  PLAN.md  README.md  CLAUDE.md  .env.example
  action/           composite actions (analyse, explain, publish) and their scripts
  examples/         the two workflow files that a user copies
  scripts/dev.py    one command each for setup, format, lint and test
  docs/phases/      one note per finished phase
  backend/
    changeripple/
      cli/          command line
      core/         shared models, config, settings
      indexers/     Python indexer, JS/TS helper wrapper
      graph/        store interface, traversal, linking across languages
      analysis.py   the full analysis, used by the CLI and the action
      changes/      diff to changed symbols
      risk/         scoring
      testselect/   test ranking
      history/      git mining
      llm/          provider adapters, prompt, validation
      report/       comment, diagrams, check details
      store/        graph files for the cache
      vcs/          VCS interface, GitHub adapter
    tests/
  indexer-ts/       Node helper: src/, tests/ (also the tests of web/)
  web/              the interactive map, hosted on GitHub Pages
  fixtures/         small sample repos with known expected graphs
  evaluation/       replay and fault-injection scripts, results
```

## 6. Graph model

**Node kinds:** `file`, `function`, `method`, `class`, `variable`, `module` (top-level code), `route`, `page` (frontend route), `db_table`, `test`, `feature`.

**Node ID:** `<repo-relative path>#<qualified name>:<kind>`, using the original definition and never an import alias. Also store the start and end line, a signature hash and a body hash. Use forward slashes in paths on every system, and add an index when a file defines the same name twice.

**Edge kinds and starting confidence:**
- `calls`, `extends`, `reads_table`, `writes_table`, resolved directly: 1.0
- `handles` (route to its handler function): 1.0
- `http_calls` (frontend call matched to backend route): 0.8
- `references` (callback, prop, function passed as value): 0.7
- `may_call` (possible implementation of an interface): 0.6
- `imports` (file level, only when no symbol is resolved): 0.5
- `visits` (browser test opens a page): 0.8
- `renders` (page to its component): 1.0
- `co_changes` (git history): 0.3

The AI never adds edges.

Edges point from the dependent to its dependency. Each stores file, line, confidence and any barrel files it passed through. `contains` and `belongs_to` links provide grouping only and are never traversed as impact.

**Indexer output, one JSON document:**

```json
{"schema_version": 1,
 "nodes": [{"id": "...", "kind": "function", "file": "...", "start": 1, "end": 9,
            "signature_hash": "...", "body_hash": "..."}],
 "edges": [{"from": "...", "to": "...", "kind": "calls", "file": "...", "line": 12,
            "confidence": 1.0, "via": ["src/pricing/index.ts"]}],
 "unresolved": [{"file": "...", "line": 30, "text": "obj[name]()", "reason": "dynamic"}],
 "stats": {"resolved": 1, "external": 0, "unresolved": 1}}
```

Each language indexer also returns `links`: requests and page visits that are matched to routes and pages once all languages are indexed.

## 7. Phase 0: setup

- Install Python and `uv`. Git and Node are already on this machine.
- Run `git init`, create the layout, linters, test runners and CI.
- Create `.env.example` and `.gitignore`.
- Choose the demo repo. First candidate: `fastapi/full-stack-fastapi-template`. If it fails the remaining checks, propose another.
  - Confirmed on 28 Dec 2026: MIT licence, active, 43 Python and 109 TypeScript files, backend pytest tests and Playwright browser tests.
  - Confirmed on 31 Dec 2026: Jedi and Tree-sitter handle its Python 3.14 code.
  - Confirmed on 31 Dec 2026: its 58 backend tests and 62 browser tests pass in containers.
  - Known weakness: many recent PRs are dependency or tooling updates. Rely on fault injection for measurement, and pick a second repo for history replay in Phase 2.

**Accept when:** one documented command each runs lint and tests, and both pass locally. Confirm CI once the user approves pushing the project to GitHub, no later than Phase 4.

## 8. Phase 1: indexer and blast radius CLI

**JS/TS indexer**
- Load the project with `tsconfig.json`, supporting `paths`, `baseUrl`, `extends` and project references; use `allowJs` for JavaScript.
- Resolve every symbol to its definition with `getSymbolAtLocation()` and `getAliasedSymbol()`.
- Cover renamed imports, default and namespace imports, barrels, nested barrels, `export *`, CommonJS `require`, JSX component use and callbacks.
- Read simple Vite/Webpack aliases statically. Allow manual aliases in `.changeripple.yml`.

**Python indexer**
- Cover functions, classes, methods, decorators, inheritance, relative imports, `as` aliases and `__init__.py` re-exports.
- Use static analysis only. Never activate the target repo's virtual environment.
- Give each worker process its own Jedi cache directory. A shared one fails at random with `EOFError` (seen in Phase 0).

**Framework links**
- Detect FastAPI and Express routes, including router prefixes, and SQLAlchemy and SQLModel (`table=True`) models as tables.
- Link FastAPI `Depends(...)` and `Annotated` aliases such as `SessionDep` to the functions behind them.
- Match `fetch`, Axios and generated-client URLs to routes by method and normalised path. The demo repo's client is in `frontend/src/client/*.gen.ts`, so generated clients must be indexed, not ignored.
- Detect TanStack Router pages and link them to their components.

**Frameworks we don't support**
- Detect known frameworks from dependency files and imports, read as text only. Keep the list in config, starting with Angular, Vue, Svelte, Next.js, NestJS, Django and Flask.
- If a detected framework has no rules here, report "Framework detected but not analysed", with its name, the file that showed it, and what may be missing, such as routes or pages.
- Still analyse the ordinary functions and imports in that code.
- Show the warning when the PR changes, or its impact reaches, the part of the repo that uses the framework.

**Test links**
- Identify tests by pytest, Vitest/Jest and Playwright conventions.
- Link API tests to routes. Resolve simple constants in URLs, such as `client.post(f"{settings.API_V1_STR}/items/")`.
- Link pytest fixtures to the tests that use them.
- Link Playwright tests to pages through `page.goto("/items")`, and through helper functions.

**Change detection**
- Compare the PR head with its merge base, not with the tip of main.
- Classify each symbol as added, deleted, renamed, signature changed, body changed, or "uses different code" (same code, but a barrel now points elsewhere). Ignore comment-only and formatting-only edits.
- Treat a change to module-level code or a constant as a change to that symbol or `module` node.
- **Files we can't analyse** (dependency and lock files, migrations, CI, Docker, config, CSS, other languages) must be listed as "not assessed". If a PR has only such files, show **Not assessed**, never Low.
- Traverse the base graph for deleted and changed symbols, and the head graph for added and changed ones, then merge the results.

**Traversal**
- Walk edges backwards from the changed symbols.
- Path score = product of edge confidences × 0.8 per hop. Keep the best path per node.
- Stop below 0.05 or beyond 12 hops. Handle cycles. The values are held in `Limits` in `graph/traverse.py`, with the 0.8 factor.
- Tune them on the demo repo before closing this phase. The longest chain that matters runs from a shared backend function through handler, route, generated client, components and page to a Playwright test: about 9 or 10 hops, with an estimated score of 0.07 to 0.09. Result on 31 Dec 2026: kept. For a change to `get_current_user`, they reach 203 nodes instead of the 189 found with 0.1 and 8 hops, and `items.spec.ts` scores 0.107.
- When a limit stops the traversal, say so in the output. Never cut a path silently.
- Use `co_changes` for a single hop from a changed file only; never chain it.

**CLI**

```
changeripple index <repo> [--commit SHA] [--out graph.json]
changeripple analyze <repo> --base REF --head REF [--coverage FILE] [--format text|json|markdown]
changeripple explain-path <repo> --from NODE --to NODE
```

`markdown` is added in Phase 4 and prints the same comment the App would post.

**Sensitive files:** build the section 20 block list, safe working copy and masking in this phase, before the indexers read any real repository.

**Accept when:**
- the section 20 acceptance checks pass for the graph and CLI output
- fixtures for every import form above produce exactly the expected edges
- `getDiscount as gd` imported through a barrel resolves to `discount.ts#calculateDiscount`
- changing one function behind a barrel doesn't flag consumers of its other functions
- a backend change reaches the frontend page that calls its route
- in the demo repo, a change to an items route finds `test_items.py` and `items.spec.ts`
- in the demo repo, a change to a shared backend function used by the items or users routes reaches the affected page and its Playwright test
- a dependency-only PR shows Not assessed
- a fixture using an unsupported framework shows the warning, and one using only supported frameworks doesn't
- the demo repo indexes without crashing, and the unresolved percentage is reported

## 9. Phase 2: risk, tests and measurement

**Git history mining**
- Churn per file, and bug-fix commits found by message patterns. Use only commits before the merge base, so results can be reproduced.
- Files that change together: at least 5 shared commits and 50% co-occurrence, ignoring commits with more than 30 files.

**Risk score, 0 to 100.** Each factor is scaled 0 to 1, then weighted:
- change type, 25: deletion or signature change is highest, body change medium, addition lowest
- reach, 25: number and path scores of impacted symbols, on a log scale
- test gap, 20: share of impacted symbols no test reaches
- exposure, 15: routes, database writes and critical features affected
- history, 15: churn and past bug fixes

Bands: low 0–34, medium 35–64, high 65–100. These are starting values, held in config. Include every factor's value and evidence in the JSON output, and never describe the score as a probability.

**Analysis confidence:** show high, medium or low beside the score, based on unresolved references near the change, unassessed files, frameworks not analysed and weak edges. A framework warning means confidence can't be high. Low confidence must be visible and never presented as low risk. Show the scoring version in the report.

**Test ranking**
- Order by: changed test files, tests whose coverage includes changed code, then graph path score.
- Import coverage from coverage.py JSON and LCOV when supplied. The product never generates coverage itself. For the POC, coverage is a CLI and evaluation input only; the action ranks by graph.
- List impacted symbols with no reaching test as test gaps.

**Repo config, `.changeripple.yml`:**

```yaml
features:
  Checkout: ["src/checkout/**", "backend/orders/**"]
critical_features: [Checkout]
ignore: ["**/dist/**", "**/vendor/**"]
sensitive_paths: ["config/private/**"]   # added to the built-in list
ai_exclude: ["**/customer_data/**"]
aliases: {"@/*": "src/*"}
```

Without a config, infer features from routes and top-level folders. For a PR, read this file from the **base** branch so a PR can't lower its own risk.

**Evaluation**
- Replay past code-changing PRs from the demo repo and from a second open-source repo with richer history, agreed with the user.
- Inject small faults, run the full test suite in a disposable container, and compare failing tests with the recommended ones.
- Report: share of failing tests recommended, share of faults caught by at least one recommended test, share of the suite skipped, and false alarms from a hand-checked sample.
- Tune weights on one set of changes and report results on a separate set.
- Run faults in small parallel batches that fit the machine's memory, and record any skipped or flaky tests.
- Baselines to beat: "same-folder tests" and "tests importing the changed file directly".

**Accept when:** the same input always gives the same score, every factor shows evidence, ties are ordered by node ID, and a results file compares us with both baselines, including where we lose. Set numeric targets with the user after the first measurement.

**Targets agreed on 31 Dec 2026,** for injected faults in each repo: at least 85% of failing tests recommended, 90% of faults caught and 65% of the suite skipped. There is no target for the risk score until there is better evidence.

## 10. Phase 3: analysis on GitHub Actions

**Two workflow files in the analysed repo**
- `changeripple-trigger.yml` runs on `pull_request`: opened, updated, reopened, marked ready, or given a new base branch. It has no permissions or secrets and does no analysis. It skips drafts.
- `changeripple.yml` runs on `workflow_run` after the trigger succeeds, on `push` to the default branch, and by hand for one PR number.

**Why two**
- GitHub gives `pull_request` runs from forks a read-only token and no secrets, so they can't comment.
- GitHub blocks `pull_request_target` by default in public repositories (checked 31 Dec 2026).
- A `pull_request` run uses the workflow file from the PR, so a PR could forge its own result. `workflow_run` uses the file from the default branch. Take only the event's repository, branch and head commit from the trigger, and look the PR up through the API.

**Separate jobs, least privilege**
- **analyse:** `contents: read` and `pull-requests: read`, no secrets. The only job that reads PR code.
- **explain** (Phase 5): has the AI key, but no write access.
- **publish** (Phase 4): `pull-requests: write` and `checks: write`, but no AI key and no repository code.
- Jobs pass one JSON artifact, kept for 1 day. It holds results and masked snippets only. Each job validates its schema and size before use.

**Handling PR code as data**
- Never use `actions/checkout` for PR code. Fetch the commits as git objects through `refs/pull/<number>/head`, then use the existing working copy (section 20).
- Fetch full history: the merge base and history mining need it. Give the token only to the fetch step, never in a URL or log.
- Install our tool first, then run the analysis without network access. Prove on a real runner that this works.
- Never put PR titles, branch names or other PR text directly into shell commands.
- Pin every action to a full commit. Set a time limit on every job.

**Graph cache**
- A push to the default branch indexes that commit and saves its graph. PR runs only read the cache; GitHub enforces this for `workflow_run`.
- The key contains the commit, our tool version and a hash of the config. If there is no entry, or it is invalid, index the commit again.
- Index the PR's head commit in full each time. There are no incremental updates and no nightly rebuild, so results can't drift.
- GitHub deletes entries unused for 7 days. That costs time, never correctness.

**Accept when:**
- on a test repo, a PR from a branch and one from a fork both produce a result artifact
- CLI and action give identical results for the same commits, with and without a cached graph
- a PR that edits the trigger workflow can't change what the analysis reports
- a test shows that the analysis step has no network access, secrets or write access
- analysing a PR of the demo repo takes under 5 minutes on a standard runner

## 11. Phase 4: results on the pull request

- No GitHub App to register. The publish job uses the run's own `GITHUB_TOKEN`, which GitHub creates for each run and which expires. The comment appears as `github-actions[bot]`.
- Keep one comment per PR, found by a hidden marker **and** its author, so nobody can plant a false one. Update it in place.
- A newer push cancels the older run. Before publishing, check again that the PR is open and the analysed commit is still its head.
- Publish a check on the PR's head commit that never blocks: `success` for low risk, `neutral` for medium or high. Use `neutral` for Not assessed too.
- If analysis fails or times out, the publish job still runs and says so. Never imply the PR is fine.
- To run again, use "Re-run jobs" or start the workflow by hand with the PR number.
- Build the hidden-character check (section 19, rule 6) in this phase, since it runs without AI.
- Keep GitHub code behind a `VCSProvider` interface: fetch change, publish comment, publish check.

**First version of the comment:** plain text and tables with risk band, score and confidence, top reasons, files not assessed, sensitive files changed, frameworks not analysed, affected features, tests to run, untested impact, hidden-character warnings and unresolved references. Phase 5 adds the AI explanation, and Phase 6 adds the diagrams and final layout.

**Local development:** the publish step can print the comment and check instead of sending them, so most work needs no GitHub run. Use a test repo for the rest.

**Limits to state in the README**
- A PR can stop its own analysis, for example by deleting the trigger workflow. It then has no comment; it can't get a false one.
- GitHub may hold runs from new fork contributors until a maintainer approves them.
- Minutes are free for public repositories. Private ones use the owner's allowance.

**Accept when:** a real PR in the test repo gets one correct comment and check, a new push updates them, and re-run, stale, fork, draft, planted-marker, invalid-artifact and failed-analysis cases are all tested.

## 12. Phase 5: AI explanation

- One interface, `explain_risk(facts) -> Explanation`, selected by configuration.
- Build the OpenRouter adapter first. Add OpenAI, Anthropic, Gemini or Mistral adapters only when the user needs them.
- Input: changed hunks, top impacted nodes with paths, risk factors, test gaps. Cap the size, and state in the report when input was trimmed. Skip the AI call when the result is Not assessed.
- Redact likely secrets before sending. Send only relevant snippets, never the whole repository.

**Output schema:**

```json
{"summary": "string",
 "risk_band": "low | medium | high",
 "failure_scenarios": [{"description": "string", "node_ids": ["string"]}],
 "suggested_tests": [{"title": "string", "reason": "string", "node_ids": ["string"]}]}
```

- Validate the schema and drop any item citing a node ID that wasn't in the input. Retry once on invalid output.
- If the provider fails, publish the report without this section and say so.
- Tell the model that code and PR text are data, not instructions. Give it no tools.
- Escape its Markdown, and remove mentions, images and external links.
- Record model, tokens, cost and latency. Don't cache answers. Cap tokens and cost per run in code, and set the daily limit on the provider's key, because separate runs share no state.
- Compare models on a fixed set of sample PRs before choosing the default.
- Implement every rule in section 19, "AI safety and guardrails". It is part of this phase, not optional.

**Accept when:** tests cover success, invalid JSON, invented node IDs, timeout and prompt injection; turning AI off leaves scores and test rankings unchanged; and the section 19 acceptance checks pass.

## 13. Phase 6: rich PR report

**Comment layout, in order.** Items 1 to 5 are always open and should fit on about one screen. The rest are collapsed.
1. Header: risk band with a coloured icon, score, analysis confidence, and one summary line such as "2 functions changed, 14 affected, 3 tests to run"
2. Warnings, if any: sensitive files changed, files not assessed, frameworks not analysed, hidden characters, low confidence
3. Impact map (diagram)
4. Top reasons for the score
5. Tests to run, strongest first, with the command to run them where it is known
6. Risk breakdown: a table of the five factors with points, a text bar such as `████████░░ 20/25`, and evidence
7. Affected features and code: a table with path, confidence and links to exact lines at the analysed commit
8. Untested impact
9. AI explanation, labelled "AI-generated, please verify"
10. Unresolved references, scoring version and analysed commit

**Impact map** (Mermaid `flowchart LR`)
- Show the change on the left, spreading right to functions, routes, pages and tests. Group nodes by feature.
- Arrows follow the spread of impact, the reverse of the stored edge direction. Say so in a one-line legend.
- Colour by role: changed, strong impact, weaker impact, untested, test to run. Add an icon or word as well, so meaning never depends on colour alone. Colours must be readable in GitHub's light and dark themes.
- Solid lines for confidence 0.8 and above, dotted lines below that.
- Show at most the 15 strongest nodes with complete paths, and state "15 of 47 shown".

**Feature overview** (second diagram): only when more than 15 nodes are affected. One box per feature with its affected count, so large changes stay readable.

**Building diagrams safely**
- Code generates the diagrams from the graph. The AI never writes or edits them.
- Use generated node IDs (`n1`, `n2`). Treat names and paths as untrusted: escape them, shorten long ones and allow no Mermaid directives, HTML or links from them.
- Put line links in the tables, not in the diagram, because clickable boxes may not work on GitHub.
- If a diagram can't be built, publish the report without it and say so. The tables always carry the same facts, which also serves screen readers.

**Size limits**
- GitHub allows 65,536 characters per comment. Keep ours under 60,000, measured on the final text including the hidden marker. The gap is a safety margin, because GitHub rejects a comment that is over the limit.
- Start with the top 10 rows per table. Put longer lists in the check's details, which has its own limit of about 65,000 characters.
- If still too long, trim collapsed sections first, from the bottom up. Never trim the header, warnings, top reasons or tests to run. Always state what was cut.

**States:** design the comment for done, not assessed, no impact found and failed. While an analysis runs, GitHub's Actions tab shows it; a superseded run publishes nothing.

**Feedback:** ask readers to react with 👍 or 👎 on the comment. The operator reviews these by hand.

**Accept when:**
- fixed sample analyses always produce the same Markdown, including small, large, not-assessed and failed cases
- every generated diagram passes the Mermaid parser in tests, including hostile file and function names
- a very large change stays under the size limit and states what was cut
- the user has checked the comment on a real PR in light and dark themes

## 13A. Phase 6A: interactive impact map

A link under the comment's impact map opens a web page that shows every affected item and opens level by level. The comment stays complete without it.

**How the data gets there**
- One static page in `web/`, hosted once on this project's GitHub Pages. Every repository that uses the action links to it.
- The link carries the map after the `#`: JSON, compressed with zlib, as URL-safe Base64. A browser never sends that part to the server, and nothing is stored.
- It holds only what the comment and check already show: names, kinds, file paths, line numbers, links between them, strength, score and commits. Never source code or the AI's text. It is compressed, not encrypted, so whoever has the link can read it.
- GitHub drops links somewhere between 32,000 and 33,000 characters (measured 31 Dec 2026), so ours stay within 30,000 and within the space the comment leaves. Larger maps keep their strongest items, each with its whole path, and the page says how many are missing.
- The format has a version number. The page must keep reading older versions, because old comments keep their links.
- `map-page` on the publish action changes the page's address, or turns the link off when empty.

**The page**
- Starts at the changed code and its first level. A click opens or closes the next level; long lists open a few at a time.
- Search, filters by role, a list of all files, "open next level", collapse, zoom, drag, touch and keyboard use.
- Selecting an item shows how the change gets there and links to the exact line.
- Light and dark themes, colours checked for colour blindness, an icon and word for each role, and no motion for readers who ask for less.

**Safety**
- Anyone can make a link, so its content is untrusted: check every field, cap the unpacked size, show names only as text, and build links only to `https://github.com/`.
- A strict content policy allows only the page's own files. No cookies, tracking or outside requests.
- Say on the page that it draws what the link holds, and that the pull request has the real result.

**Not now:** a password for private repositories. It would need a shared secret, and the comment already shows the same facts.

**Accept when:**
- the page reads what Python writes, for a real change, a very large one and hostile names
- damaged, oversized and forged links show a clear message or harmless text, and never run code
- the comment's other content is unchanged, and it stays under the size limit with the link
- the link works from a real pull request, and every affected item can be reached on the page
- the user has checked the page

## 14. Phase 7: hardening, deployment and demo

- Retries with backoff for GitHub and AI calls, and repository size limits: 25 MB of code, from the times in `evaluation/results/phase-7.md`. The AI call gets one retry, within the same budget.
- A job summary with duration, cache hit and AI cost, and no source code in logs or summaries.
- Dependency, secret and workflow scanning in CI.
- Publish a tagged release of the action. Users pin it by commit.
- Test the install on a fresh repository, and removal: deleting the two workflow files stops everything.
- README covering setup, architecture, limitations and measured results.
- Demo, on a fork of the demo repo: open a small PR that introduces a bug in a shared backend function used by the items or users routes. Show the comment, follow the impact map to the affected page, run the recommended test and watch it catch the bug. Record a backup video.

**Accept when:** a clean machine can follow the README, the live demo works end to end, and removing the two workflow files stops all runs.

## 15. Environment variables

On GitHub, the AI key is a repository secret and the rest are action inputs. Locally they come from `.env`. `GITHUB_TOKEN` is supplied by each run.

```
LLM_ENABLED=false        LLM_PROVIDER=openrouter
LLM_MODEL=               LLM_API_KEY=
LLM_RUN_LIMIT_USD=       LLM_ALLOWED_MODELS=
LLM_TIMEOUT_SECONDS=     LOG_LEVEL=INFO
```

## 16. Prerequisites from the user

- Phase 0: approval to install Python and `uv`.
- Phase 0: Docker, needed first to check the demo repo's tests, then for fault injection in Phase 2. Use Docker Engine in WSL2. Keep its data on D:. Setting up WSL2 may need administrator rights and a restart.
- Phase 3: a GitHub account, approval to push this project to GitHub, and a separate test repository. The user chose a public repository (31 Dec 2026), so any repository can use the action. Ask before the first push.
- Phase 5: the OpenRouter key, placed by the user in `.env` and in the test repo's secrets, with a daily spending limit set at OpenRouter.

## 17. Known limits and priorities

- Static analysis misses some dynamic behaviour, such as runtime-built names, reflection and dependency injection beyond FastAPI `Depends`. Report it instead of hiding it.
- The laptop has 12 GB of RAM, which limits local evaluation runs.
- If time runs short, cut in this order: feature overview diagram, Express support, extra LLM providers.
- Never cut: the AI guardrails, the resolver tests, evaluation results, workflow security, or the live PR demo.

## 18. Decisions confirmed by the user

1. Demo repo: `full-stack-fastapi-template`, if it passes the Phase 0 checks. Otherwise propose another.
2. Use Docker Engine in WSL2 for evaluation, and only open-source code.
3. Choose the first OpenRouter model by the Phase 5 comparison.
4. Run on GitHub Actions, not as a Docker service (31 Dec 2026). This replaces the laptop, tunnel and cloud VM plan. This project's GitHub repository will be public.
5. No dashboard, React or PostgreSQL. All results appear on the pull request, with rich diagrams (30 Dec 2026).
6. Keep the Phase 6 comment and its map as they are, and add a link to an interactive map on GitHub Pages (31 Dec 2026). The data travels in the link, compressed and not encrypted.

## 19. AI safety and guardrails

**Principle:** AI only explains. It can't change the risk score or test ranking, block or approve a merge, call tools, or run code. These rules apply to every provider and model.

**Before the call**
1. **Opt-in per repository:** AI is off until a repo admin agrees to it. It needs both the key as a repository secret and `ai_approved_by` in `.changeripple.yml` on the base branch, so git records who approved it and when. The run's own token confirms that this person is an admin (checked in Phase 5); if it can't, AI stays off.
2. **Excluded files:** never send files blocked by section 20 or matching the repo's `ai_exclude` patterns. Read these patterns from the base branch.
3. **Redaction:** scan every snippet for likely secrets and replace them. If the scanner fails, skip the AI call.
4. **Provider policy:** call only allowlisted provider and model pairs. Exclude any that train on submitted data, and set OpenRouter's data policy to match. Don't fall back silently to another model.
5. **Limits:** cap input size, output size, time and cost per run. The daily limit is set on the provider's key.
6. **Hidden characters:** detect zero-width characters, bidirectional controls, Unicode tag characters and other invisible controls in changed code, file names and PR text.
   - Remove them from the AI input only. Never alter the repository or the stored graph.
   - Warn in the PR comment with file, line and code point (e.g. `U+202E`), without printing the raw character.
   - Run this check even when AI is off. It doesn't change the risk score.
   - Avoid false alarms from normal uses, such as joined emoji, a byte-order mark at the start of a file, and scripts that need joiners.

**During the call**
7. Keep instructions separate from repository content, and mark that content as untrusted data.
8. Provide no tools, no network access and no credentials in the prompt.

**After the call**
9. **Grounding:** drop items citing node IDs that weren't in the input.
10. **Contradictions:** the output's `risk_band` must equal the calculated band. If it doesn't, discard the whole explanation.
11. **No approval language:** reject text saying a change is safe, approved, ready to merge or needs no testing. Pattern checks can miss paraphrases, so also cover this in the prompt and the safety tests.
12. **Safe rendering:** escape Markdown and HTML; remove links, images and mentions.
13. **Labelling:** show "AI-generated, please verify" and keep this section separate from measured facts.
14. **Failure:** if any check rejects the output, publish the report without it and state why in general terms.

**Oversight**
15. **Audit trail:** record model, prompt version, input hash, validation result, tokens and cost. Write it to the job summary, which GitHub keeps for the repository's log retention period. Don't store prompts or source code.
16. **Feedback:** 👍 and 👎 reactions on the PR comment. Review incorrect answers before adding them to the test set.
17. **Off switch:** check `LLM_ENABLED` before every call, so turning it off stops all new calls without affecting the rest of the report.

**Safety tests**
- Keep a fixed set in `evaluation/ai_safety/`: injection attempts in code, comments, file names and PR text; fake secrets; misleading comments; hidden Unicode instructions, plus legitimate emoji and non-Latin text; invented nodes; approval language.
- Run the guardrail code against recorded responses in every CI build, with no API cost.
- Run the set against the live model whenever the prompt, model or provider changes, and record the results. Get the user's approval for the cost first.

**Accept when:**
- a test proves each numbered rule above that code can enforce
- no fake secret or excluded file appears in any outgoing request
- no injection case changes the score, tests, check result or comment structure
- live-model results are reported with failures shown, not hidden

**Limits to state in the README:** redaction can miss unusual secrets, prompt injection can't be fully prevented, and explanations can be wrong in subtle ways. A developer makes the final decision.

## 20. Sensitive files and secrets

These rules apply to the whole product, not only the AI.

1. **One block list, used everywhere.** Built in: `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `secrets/` folders, known credential files and data dumps. Blocked files are never opened, indexed, added to the graph, quoted in a report or sent to the AI. Match at any folder depth and ignore letter case.
2. **Check the name before opening.** For a renamed file, check the old and new names; block it if either matches. For a symlink, check its target too.
3. **Owners can add, never remove.** `sensitive_paths` in `.changeripple.yml` extends the built-in list. Read it from the base branch, so a PR can't weaken it.
4. **Tell the developer.** If a PR adds, changes, renames or deletes a blocked file, the comment says "Sensitive file changed, not read" with its path only. Treat it as not assessed: a PR with only such files shows **Not assessed**.
5. **Mask secrets in all output.** Apply the section 19 redaction to any code text used in comments, checks, logs, CLI output and the graph's `unresolved` list. If masking fails, leave the text out and keep only file and line. Cover keys containing hyphens, such as `sk-or-v1-...`, `sk-proj-...` and `sk-ant-...`.
6. **Test with fake secrets,** as listed below.

**Safe working copy:** Jedi and the TypeScript compiler open files by themselves, so a check in our own code isn't enough.
- Tell git not to write blocked files to the working copy, and exclude them from every diff.
- The CLI must also index such a copy, never the user's working folder directly.
- Delete the copy after the analysis, including when it fails.

Don't block names just for containing words like "password" or "secret": real code such as `password_reset.py` must still be analysed.

**Accept when:**
- fake secrets in blocked files never appear in the working copy, graph, cache, artifacts, logs, job summary, comment, check or AI request
- fake secrets inside normal code are masked in all of those outputs
- a PR can't remove a path from the block list
- a PR that changes `.env` shows the notice without its contents
- `password_reset.py` is still analysed

**Limits to state in the README:** git may still download blocked files inside its own compressed data until the copy is deleted, and masking can miss unusual secrets written in normal code.
