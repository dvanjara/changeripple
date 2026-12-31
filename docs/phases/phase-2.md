# Phase 2: risk, tests and measurement

**Status:** done
**Date:** 31 Dec 2026

## What was built

- **History** (`history/`): commits and fixes per file in the last year, and files that usually change together. Time counts back from the merge base, so results don't depend on today's date.
- **Risk** (`risk/`): five factors with points and evidence, a scoring version, features, and a separate analysis confidence. Nothing assessed means no score, not a low one.
- **Tests** (`testselect/`): ranking, test gaps, and `--coverage` for coverage.py JSON and LCOV.
- **Evaluation:** injected faults run against real test suites in containers, a replay of past commits, and `evaluation/results/phase-2.md`.
- **Indexer fixes found by measuring:** special methods such as `__iter__`, property setters, fallbacks in `except ImportError`, and the types of `self.x`.
- **Safety fix:** Jedi may import only standard library modules.

## Decisions

- **Changes to tests add no product risk,** but those tests are recommended first.
- **An unused interface that is removed or changed** counts 0.4 for change type, not 1.
- **Files that change together** are a hint, one hop only. They don't count towards reach.
- **Weights stay at the plan's starting values.** The data gives no basis for tuning them.

## Acceptance checks

- Same input, same score: `test_the_score_is_explained_and_repeatable`, and two separate runs on a real demo commit gave identical JSON.
- Every factor shows evidence: the same test.
- Ties ordered by node ID: `test_equal_scores_are_ordered_by_node_id`.
- Results compare both baselines, including where we lose: `evaluation/results/phase-2.md`.
- `scripts/dev.py check`: 139 Python and 33 TypeScript tests pass. `evaluation/check_demo.py` still passes.
- Targets agreed with the user, for injected faults in each repo: at least 85% of failing tests recommended, 90% of faults caught and 65% of the suite skipped. Both repos meet them on the reporting set. They were set after the measurement, to guard against getting worse.

## Known gaps

- **The risk score isn't shown to predict damage.** Rank correlation with failing tests was 0.11 and 0.01.
- Many recommended tests pass: precision is 33% on httpx and 65% on the demo.
- On the demo replay, "uses the file directly" does slightly better than we do.
- Faults were injected only in Python, and browser tests weren't run. JavaScript and TypeScript are unmeasured.
- Coverage import has unit tests, but hasn't been measured on a real report.
- Indexing httpx takes 30 to 50 seconds. An attempt to speed it up showed no clear gain.

## Needed for Phase 3

- The user's go-ahead to start.
- Stored graphs, so that an analysis doesn't index both commits every time.
