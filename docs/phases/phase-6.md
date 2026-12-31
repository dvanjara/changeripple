# Phase 6: rich PR report

**Status:** open. Everything is built and tested; the user still has to check the comment on a real pull request in light and dark themes.
**Date:** 31 Dec 2026

## What was built

- **Impact map and feature overview** (`report/diagram.py`), drawn from the graph in Mermaid.
- **New comment layout** (`report/pull_request.py`), in the order of PLAN.md section 13, with links to exact lines and closed sections for the details.
- **Test commands** (`indexers/runners.py`) for pytest, Playwright, Vitest and Jest.

## Decisions

- **The map gives the strongest route, page and test a place first,** then fills up by strength. By strength alone, a shared function would show only functions.
- **The overview has one arrow into each feature,** the strongest way in. With every link drawn, the arrows crossed too much to read.
- **Labels are written as character numbers** wherever a character could mean something to Mermaid, Markdown or HTML.
- **Commands hold only plain file names,** because people paste them into a shell. Others are counted, not shown. A tool that isn't clear is never guessed.
- **An icon is never green when we don't know:** low confidence and "not assessed" are white.
- **Mermaid and jsdom are test packages only.** The action doesn't install them.

## Acceptance checks

`scripts/dev.py check`: 296 Python and 33 TypeScript tests pass. The rehearsal and zizmor pass.

| Check | Result |
|---|---|
| Fixed samples always give the same Markdown | `backend/tests/samples/`: small, large, warnings, no impact, not assessed, failed |
| Every diagram passes the Mermaid parser, including hostile names | `test_mermaid_accepts_every_diagram`; it also checks that no box, arrow or link is added |
| A very large change stays under the limit and states what was cut | `test_large_changes_stay_within_the_limits`, `test_a_very_long_comment_loses_closed_parts_from_the_bottom` |
| Works on GitHub | PRs 1 to 3 in `dvanjara/changeripple-test`; GitHub draws the map on PR 2 in both themes |
| Hostile names on GitHub | Its Markdown service made no links, images, scripts or mentions from them |
| The user has checked it in both themes | **Open** |

## Known gaps

- A long chain makes the map's text small. On PR 2 it has nine steps, and needs GitHub's zoom buttons.
- With ten tests in the table, the open part is longer than one screen.
- The suggested commands were not run as printed.

## Needed for Phase 7

- Nothing yet.
