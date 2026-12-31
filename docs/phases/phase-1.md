# Phase 1: indexer and blast radius CLI

**Status:** done
**Date:** 31 Dec 2026

## What was built

- **Safety layer:** one block list, a working copy written from git objects without a checkout, and masking inside the `Unresolved` model.
- **JS/TS indexer** (`indexer-ts/`): imports, barrels, CommonJS, components, Express routes, TanStack pages, requests, and Playwright and Vitest/Jest tests.
- **Python indexer:** imports, classes, FastAPI routes and dependencies, SQLAlchemy and SQLModel tables, and pytest tests with fixtures. Jedi is used only for methods called on typed values.
- **Analysis:** linking across languages, change detection, traversal, framework warnings, and the `index`, `analyze` and `explain-path` commands.

## Decisions

- **No `git checkout`:** hooks, filters, symlinks and submodules can't take part. Symlinks and files over 2 MB are listed as not assessed.
- **Node runs the TypeScript source directly,** so there is no build step. This needs Node 24.
- **All symbols are compared, not only those in changed files.** A new router prefix or a barrel that points elsewhere changes code in files the PR didn't touch.
- **Invalid `.changeripple.yml` stops the analysis,** because its sensitive paths can't be known.
- **A request that matches only the end of one route** gets confidence 0.6, for base URLs set elsewhere.

## Acceptance checks

All passed. `uv run scripts/dev.py check` runs the unit tests. `evaluation/check_demo.py` makes real changes in a temporary clone of the demo repo.

- Section 20 checks for graph and CLI output: `test_workcopy.py`, `test_blocklist.py`, `test_masking.py`, and the secret tests in `test_analysis.py`.
- Every import form gives exactly the expected edges: `imports.test.ts`, `test_python_indexer.py`.
- `getDiscount as gd` through a barrel resolves to `discount.ts#calculateDiscount`: `imports.test.ts`.
- Changing one function behind a barrel doesn't flag users of the others: `imports.test.ts`.
- A backend change reaches the frontend page: demo check, for the items, settings and admin pages.
- A change to an items route finds `test_items.py` and `items.spec.ts`: demo check, 20 nodes including 10 tests.
- A shared backend function reaches the pages and their Playwright tests: demo check, `items.spec.ts` at 0.107.
- A dependency-only PR shows Not assessed: demo check and unit test.
- Framework warning, with and without: `test_analysis.py`, and none on the demo repo.
- The demo repo indexes in about 13 seconds: 1,209 nodes, 2,086 edges, 2 of 1,154 internal references unresolved (0.2%). Both are requests to its mail test server, which isn't in the repo.

The number of tests found equals what the real runners executed: 58 pytest and 62 Playwright.

## Known gaps

- The unresolved share counts only calls the indexers recognise as unknown. It isn't a measure of accuracy; Phase 2 measures that.
- A change to a shared function can reach most tests: `get_current_user` reaches 95 of 120. That is true, but it makes the ranking in Phase 2 important.
- Playwright setup projects, such as `auth.setup.ts`, aren't linked to the tests that rely on them.
- An analysis indexes both commits in full, 20 to 40 seconds on this laptop. Phase 3 stores graphs to avoid that.
- A file renamed from a sensitive name and heavily rewritten in the same PR can't be recognised.
- Reading a value from an object, such as `item.title`, doesn't create an edge to that field.

## Needed for Phase 2

- The user's agreement on a second open-source repo with richer history.
- `co_changes` edges: the traversal supports them, but nothing creates them yet.
