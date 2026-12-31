# Phase 2 results

Measured on 31 Dec 2026 with scoring version 1. Raw data is in `phase-2/`.

**In short:** we find most of the affected tests, clearly more than both baselines on injected faults. We also recommend many tests that pass. The risk score is repeatable and explained, but **nothing here shows that it predicts damage**.

## Injected faults

Each fault changes one Python function. The full test suite then ran in a disposable container. "Recall" is the average share of failing tests that we recommended. "Caught" is the share of faults with at least one failing test among the recommended ones. Only faults that at least one test noticed are counted.

**Reporting set.** These faults were not looked at while the indexer was being fixed.

| Repo | Method | Recall | Caught | Suite skipped | Precision |
|---|---|---|---|---|---|
| httpx, 26 faults | Same folder or name | 33% | 50% | 97% | 9% |
| | Uses the file directly | 66% | 69% | 77% | 5% |
| | **Ours, all reached** | **91%** | **96%** | **73%** | **33%** |
| | Ours, top 50 | 68% | 96% | 94% | 35% |
| | Ours, top 10 | 52% | 85% | 99% | 40% |
| Demo, 6 faults | Same folder or name | 50% | 50% | 89% | 19% |
| | Uses the file directly | 92% | 100% | 70% | 27% |
| | **Ours, all reached** | **100%** | **100%** | **91%** | **65%** |
| | Ours, top 10 | 93% | 100% | 94% | 66% |

**Tuning set.** The httpx misses here were used to fix the indexer, which raised recall from 64% to 94%, so these numbers are optimistic.

| Repo | Method | Recall | Caught | Suite skipped |
|---|---|---|---|---|
| httpx, 26 faults | Same folder or name | 24% | 42% | 97% |
| | Uses the file directly | 71% | 81% | 62% |
| | Ours, all reached | 94% | 96% | 71% |
| Demo, 7 faults | Same folder or name | 57% | 57% | 77% |
| | Uses the file directly | 68% | 71% | 55% |
| | Ours, all reached | 98% | 100% | 69% |

- 84 faults in total: 65 noticed by a test, 18 unnoticed, and 1 that broke the whole run (demo `f017`, left out).
- Three unchanged runs per repo gave the same totals each time, so no flaky tests were seen.
- httpx: 1 test case is skipped by the suite itself. 3 cases, from 2 test functions, fail offline without any fault and are left out.
- Only the 58 backend tests of the demo repo ran, not its 62 browser tests.

**Agreed targets,** for each repo: at least 85% of failing tests recommended, 90% of faults caught and 65% of the suite skipped. They were set after this measurement, to guard against getting worse. Both reporting sets meet them.

## Past commits

Only the code change is analysed. The answer is the set of existing test files that the authors updated in the same commit. This is weaker proof than a failing test. The counts are test files.

| Repo and set | Method | Recall | Files skipped |
|---|---|---|---|
| httpx reporting, 14 commits | Same folder or name | 36% | 94% |
| | Uses the file directly | 70% | 64% |
| | **Ours, all reached** | **100%** | **36%** |
| | Ours, top 10 files | 85% | 71% |
| | Ours, top 5 files | 77% | 85% |
| Demo reporting, 7 commits | Same folder or name | 76% | 70% |
| | **Uses the file directly** | **95%** | **55%** |
| | Ours, all reached | 95% | 47% |
| | Ours, top 5 files | 88% | 58% |
| httpx tuning, 14 commits | Same folder or name | 45% | 94% |
| | Uses the file directly | 61% | 63% |
| | Ours, all reached | 98% | 21% |
| Demo tuning, 8 commits | Same folder or name | 90% | 77% |
| | Uses the file directly | 94% | 76% |
| | Ours, all reached | 94% | 47% |

The first demo run had 10 tuning commits. Two were removed because the only updated tests were ones the commit deleted, which nobody can run. The rule applies to all methods, and it was added after seeing those two misses. The file `demo-replay.json` still holds all 10.

## Where we lose

- **Demo replay:** "uses the file directly" finds as many test files as we do and skips more.
- **Suite skipped:** "same folder or name" always skips more or nearly as much, though it misses far more.
- **Large shared classes:** nearly every httpx test creates a `Client`, so many changes reach most of its test files.
- **Missed faults, reporting set:** `WSGIByteStream.close` (all 3 failing tests missed), `BaseClient.base_url` (9 missed) and proxy settings read from the environment. Not fixed, so the set stays unseen.

## False alarms, checked by hand

Ten recommended tests that passed were taken from each repo's reporting set in a fixed hash order, and read against the source.

| Repo | Test runs the changed function, but doesn't notice | Real code link, but a condition stops the test before the function | Wrong link |
|---|---|---|---|
| httpx | 0 | 10 | 0 |
| Demo | 2 | 8 | 0 |

Typical case: a test creates a client, and the client uses `raw_host` only when a proxy is set. Static analysis can't see that. Per-test coverage could.

## Does the risk score track damage?

Not on this data. Rank correlation between the score and the number of failing tests:

| Repo | Faults | Scores | Correlation |
|---|---|---|---|
| httpx | 60 | 15 to 38 | 0.11 |
| Demo | 23 | 25 to 47 | 0.01 |

Faults that no test noticed scored slightly higher on average than noticed ones, which is partly by design, since missing tests add points. The test is also limited: every fault is a body change and has no history, so two of the five factors couldn't vary. The weights are still the starting values from the plan. They were not tuned.

Until there is better evidence, describe the score as a rule-based summary of what to look at, not as a prediction.

## Repeat the measurement

1. `evaluation/faults/make.py` creates the faults, for each repo.
2. `evaluation/faults/run_all.sh` runs the suites, inside WSL as root.
3. `evaluation/faults/score.py FOLDER RUNS.json tune|report` prints the fault tables and the false-alarm sample.
4. `evaluation/replay.py` replays commits. The reporting sets start at `1e256bce5d^` (demo) and `7c0cda153d^` (httpx).

httpx needs an image called `eval-httpx`, with its test requirements and `click==8.1.8`; newer versions of click break one of its tests.
