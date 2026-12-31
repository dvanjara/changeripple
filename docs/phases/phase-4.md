# Phase 4: results on the pull request

**Status:** done
**Date:** 31 Dec 2026

## What was built

- **Comment and check** (`report/`), also on the command line with `--format markdown`.
- **Publish job** (`action/publish`, `steps.publish`): may write comments and checks, and never gets the repository's code.
- **Hidden-character check** (`core/hidden.py`, `changes/hidden.py`): new lines, new file names, and the pull request's title and description. It doesn't change the score.
- **`VCSProvider`** (`vcs/provider.py`), so that other code hosts can be added.

## Decisions

- **The pull request is looked up again before publishing.** A wrong result file leads to a failure notice, never to a comment on another pull request.
- **Our comment is recognised by marker, author and author type.** Anyone can copy the marker.
- **All untrusted text goes into code spans.** Escaping alone isn't enough, because GitHub turns names, addresses and numbers into links after rendering.
- **Low confidence makes the check neutral,** even with a low score, and the headline says so.
- **Drafts are skipped** until they are marked ready.

## Acceptance checks

All passed. `scripts/dev.py check`: 205 Python and 33 TypeScript tests. On GitHub, in `dvanjara/changeripple-test`:

| Case | Result |
|---|---|
| One comment and check per pull request | PRs 1 to 3, including the fork (PR 3) |
| A new push updates them | PR 2 went from 28 to 56 in the same comment |
| Re-run | PR 3, second attempt, same comment |
| Stale | An older push to PR 2 was cancelled and published nothing |
| Draft | PR 1: skipped as a draft, analysed once marked ready |
| Planted marker | A copy posted on PR 3 was never changed or mistaken for ours |
| Failed analysis | Comment and neutral check say the risk is unknown |
| Invalid artifact | Unit test: damaged, foreign and missing files give the failure notice |
| Hidden character and `.env` | PR 2 shows `U+202E` and the file name, not the character or the content |
| Hostile names | A comment full of them, rendered by GitHub's own Markdown service, had no links, images, scripts or mentions |

PR 2 also ran without a saved graph, which Phase 3 had proven only in the rehearsal.

## Known gaps

- For a large change the list of tests is long: 95 for the shared login function in PR 2. The comment shows ten.
- Many tests share one strength, so the order among them is only alphabetical.
- A job that GitHub stops completely can't publish anything. The older comment then stays, with the commit it was made for.

## Needed for Phase 5

- An OpenRouter key with a daily spending limit, in `.env` and in the test repo's secrets.
- Approval for the cost of comparing models.
