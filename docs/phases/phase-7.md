# Phase 7: hardening, release and demo

**Status:** in progress. The first part, hardening, is built.
**Date:** 1 Jan 2027

## What was built

- **Retries** (`core/retry.py`): up to two more attempts for GitHub calls and git downloads, after 2 and 8 seconds or the wait GitHub asks for, up to a minute. The AI call gets one.
- **Size limits** (`analysis.py`): 25 MB of code, 50,000 files and 500 MB in total. Larger repositories get "not assessed" at once.
- **Run summary:** result, counts, time and whether the saved graph was used, next to the AI's cost. Counts only, no names or code.
- **Scans in CI** (`.github/workflows/security.yml`): known problems in packages, secrets in the whole git history, and workflow security. On every push and pull request, and weekly.

## Decisions

- **A comment is looked up again before each retry.** GitHub may have added it although its answer got lost, and a blind retry would post it twice.
- **The AI retry shares the old budget.** Each of the two requests may use half, so an outage never costs more.
- **The limit comes from measurements on GitHub's machines** (`evaluation/results/phase-7.md`), not from a laptop, which was up to nine times slower.
- **The analysis stops after 12 of the job's 15 minutes,** so that the next job can still say that the risk is unknown.

## Known gaps

- Nothing larger than 21 MB of code was measured, nor GitHub's machines for private repositories.
- `uv audit` is still experimental, so its output may change with uv. The version is pinned.
