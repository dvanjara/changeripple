# Phase 7: hardening, release and demo

**Status:** done. The user chose to leave out the backup video.
**Date:** 1 Jan 2027

## What was built

- **Retries** (`core/retry.py`): up to two more attempts for GitHub calls and git downloads, after 2 and 8 seconds or the wait GitHub asks for, up to a minute. The AI call gets one.
- **Size limits** (`analysis.py`): 25 MB of code, 50,000 files and 500 MB in total. Larger repositories get "not assessed" at once.
- **Run summary:** result, counts, time and whether the saved graph was used, next to the AI's cost. Counts only, no names or code.
- **Scans in CI** (`.github/workflows/security.yml`): known problems in packages, secrets in the whole git history, and workflow security. On every push and pull request, and weekly.
- **Releases v0.1.0**, commit `a6fd2d5`, **and v0.1.1**, commit `d83455e`, which says exactly what the AI didn't see. With a README with setup, settings, architecture, results and limits.
- **Demo repository** `dvanjara/changeripple-demo` with a pull request that hides a bug, and the script in `docs/demo.md`.

## Decisions

- **A comment is looked up again before each retry.** GitHub may have added it although its answer got lost, and a blind retry would post it twice.
- **The AI retry shares the old budget.** Each of the two requests may use half, so an outage never costs more.
- **The limit comes from measurements on GitHub's machines** (`evaluation/results/phase-7.md`), not from a laptop, which was up to nine times slower.
- **The analysis stops after 12 of the job's 15 minutes,** so that the next job can still say that the risk is unknown.
- **The demo is a copy, not a fork.** In a fork, a pull request goes to the original project by default, which could send our bug to strangers.

## Acceptance checks

| Check | Result |
|---|---|
| A clean machine can follow the README | The setup commands, downloaded from the release and run as they are, installed the action in a new repository with GitHub's default read-only rights. The comment came in under a minute. CI runs the development commands on a new machine each time |
| The live demo works end to end | The map leads to the reset-password page. Both suggested commands, run as printed, pass without the bug and fail with it (`docs/demo.md`) |
| Removing the two workflow files stops all runs | After the removal, a push and a reopened pull request started nothing |
| The AI explanation is visible in the demo | On the demo pull request, it names the bug: the stored password stays unchanged. It cost half a cent |
| Backup video | Left out by the user. It isn't part of "Accept when" |

An extra check: a pull request opened before the install gets its comment with the next push. Reopening one right after the install started nothing, since GitHub still used the old merge commit. The README says so.

## Known gaps

- The README's setup was tested in a new repository, but from the development computer, not a second one.
- Without a backup video, the demo needs a network connection.
- Nothing larger than 21 MB of code was measured, nor GitHub's machines for private repositories.
- `uv audit` is still experimental, so its output may change with uv. The version is pinned.
