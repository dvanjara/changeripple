# Phase 3: analysis on GitHub Actions

**Status:** done
**Date:** 31 Dec 2026

## What was built

- **Workflows to copy** (`examples/`): a trigger with no rights, and the workflow that does the work.
- **The action** (`action/analyse`): install, fetch with a token, restore the graph, analyse without network access, save the graph or hand over the result.
- **Steps** (`changeripple/action`, `vcs/github.py`): find the pull request behind an event, and fetch commits as git objects into a bare repository.
- **Saved graphs** (`store/graphs.py`), also for the command line with `--graphs FOLDER`.
- **Result file** (`core/result.py`), read as untrusted input.

## Decisions

- **The trigger is not believed.** The pull request is looked up through GitHub's API from the run's commit, branch and repository.
- **The cache key covers everything that shapes a graph:** commit, our own source and lock files, index settings, and files blocked as copies of secrets.
- **The analysis step loses the network, `sudo` and all job variables,** and refuses to start if the network is still reachable.
- **`index` now blocks copies of secret files,** as `analyze` already did. A saved graph could have contained one.
- **No package caches in the action.** Installing took 9 seconds in the rehearsal.

## Acceptance checks

All passed. Locally: `scripts/dev.py check` (161 Python and 33 TypeScript tests) and `evaluation/action/rehearse.sh`.

| Check | Local proof | On GitHub |
|---|---|---|
| A branch PR produces a result artifact | Unit tests | Passed: PR 2 of the test repo |
| A fork PR produces a result artifact | `test_a_fork_pull_request_gives_the_same_result_as_the_command_line` | Passed: PR 3, with a read-only token and the same result as the command line |
| CLI and action agree, with and without a saved graph | Rehearsal, on a demo repo change | Passed with a saved graph: the results of PRs 1 and 2 equal the command line's on Windows |
| A PR that edits the trigger can't change the result | None | Passed: PR 1 edits the trigger and asks for all rights. Its result is right, and lists the trigger as not assessed |
| No network, secrets or write access while analysing | Rehearsal, for network, variables and `sudo` | Passed: the step stops if the network is reachable, and the token only had read rights |
| Demo PR under 5 minutes | About 20 seconds in the rehearsal | Passed: 13 seconds |

Workflow files pass `actionlint`. The one `zizmor` finding, the `workflow_run` trigger, is a deliberate choice, explained and marked in the file.

## Known gaps

- The run without a saved graph was proven only in the rehearsal; every pull request on GitHub found one.
- GitHub didn't hold the fork's run for approval, because its author owns the test repo. A stranger's first pull request may be held.
- If one branch has open pull requests to two base branches, only the oldest is analysed.
- A pull request to a branch other than the default one reuses a graph only if its merge base was once pushed to the default branch.

On GitHub, CI passes, and a push to `dvanjara/changeripple-test` built the graph without network access.

## Needed for Phase 4

- The publish job reads `result.json` with `read_result`, and must cope with a missing file.
- Pull requests 1 to 3 in the test repo stay open, to try the comment and check on.
- The test repo pins the action to a commit. Update the pin after each change to the action.
