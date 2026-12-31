# Phase 6A: interactive impact map

**Status:** done. The user confirmed the comment and the page on 31 Dec 2026.
**Date:** 31 Dec 2026

## What was built

- **The page** (`web/`), at https://dvanjara.github.io/changeripple/. It opens the map level by level, with search, filters, a list of all files, the way to each item, and light and dark themes.
- **The link** (`report/map_link.py`), under the impact map in the comment. It carries the whole map.
- **Hosting** (`.github/workflows/pages.yml`), which publishes `web/` when it changes on `main`.

## Decisions

- **The data travels in the link.** Nothing is stored, no job needs more rights, and the browser doesn't send it to the server.
- **Each item has one way in, the strongest.** That makes the map a tree, which can open level by level. An item may also be reached in other ways that the page doesn't show.
- **Plain HTML, CSS and JavaScript, not Tailwind or Bootstrap.** The page then needs no build step and loads nothing from other sites, so its content policy can be strict. The two fonts are hosted with it.
- **The report comes first.** The link gets only the space the comment leaves, and a problem with it never costs the report.
- **Lists open eight at a time,** so one click never floods the screen.
- **The colours were chosen by script** for colour blindness on both backgrounds. Each role also has an icon and a word.

## Acceptance checks

`scripts/dev.py check`: 310 Python and 41 TypeScript and page tests. zizmor has no findings.

| Check | Result |
|---|---|
| The page reads what Python writes | `test_map_link.py` reads links with the page's own code: real, very large and hostile |
| Bad links are harmless | `web-map.test.js`: 27 damaged, oversized or forged links are refused; hostile names stay text |
| The rest of the comment is unchanged | `test_the_comment_only_gains_one_line`, for every sample; the limit is tested with a very large change |
| Works from a real pull request | Clicked on PR 2: the map opens, and all 204 items can be reached. PR 3, from the fork: all 21. Links to the code open |
| The user has checked the page | Confirmed by the user on 31 Dec 2026 |

## Known gaps

- GitHub doesn't let a link in a comment open a new tab by itself. Readers can use Ctrl+click or the middle button.
- Tested in Edge only, at desktop and phone size. Not in Firefox or Safari, nor on a real phone.
- The link is compressed, not encrypted. Private repositories may want to turn it off with `map-page: ""`.
- The container rehearsal wasn't repeated. The real runs on GitHub covered the changed step.

## Needed for Phase 7

- Nothing yet.
