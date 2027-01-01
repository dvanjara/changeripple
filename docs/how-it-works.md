# How ChangeRipple works

Answers to common questions. The examples come from the [demo pull request](https://github.com/dvanjara/changeripple-demo/pull/1), where a change to `update_user` breaks the reset-password page.

## Why are there two workflow files?

For security. One only notices that a pull request changed, and the other does the work.

| File | Role | Access |
|---|---|---|
| `changeripple-trigger.yml` | A doorbell: "a pull request was opened or updated" | None |
| `changeripple.yml` | Analyses the change, asks the AI, posts the comment | Only what each job needs |

GitHub runs a `pull_request` workflow as it is written **in the pull request**, so its author can edit it. For pull requests from forks, GitHub therefore gives no secrets and only read access. A `workflow_run` workflow always comes **from the default branch**, where a pull request can't change it. So the first file rings the bell, and the trusted second file responds.

It has three jobs, and none has the code, the AI key and the right to write at the same time:

1. **analyse** reads the code but never runs it. It can't write, and has no AI key.
2. **explain**, optional, has the AI key but no access to the repository. It gets selected, masked facts.
3. **publish** writes the comment and the check, but never gets the code.

`changeripple.yml` also runs on a push to the default branch, to save the graph, and by hand with *Run workflow*. Both files must be on the default branch.

## How is the impact graph built?

The graph records who uses what. It is built by reading code, without AI.

1. **Copy:** files are taken from git into a temporary folder. Sensitive ones, such as `.env` and keys, are left out.
2. **Nodes:** functions, classes, routes, pages, database tables and tests. Python is read with Jedi, TypeScript with its own compiler.
3. **Edges:** the links between them, each with a confidence:

   | Link | Confidence |
   |---|---|
   | Direct call, inheritance, route handler, table read or write, rendering a component | 1.0 |
   | Frontend request to a backend route, or a visit to a page | 0.8 |
   | Reference to a name | 0.7 |
   | Possible call | 0.6 |
   | Import only | 0.5 |
   | Files that often change together in git history, for one step only | 0.3 |

4. **Join:** a request to `/api/v1/reset-password/` is matched to the backend route with that path. A less exact match lowers the confidence.

To find the impact, the links are followed backwards from the change. Each step multiplies the strength by the link's confidence and by 0.8:

| Step | Strength |
|---|---|
| `update_user`, changed | 1.00 |
| `reset_password` | 0.80 |
| its route | 0.64 |
| `LoginService.resetPassword` in the frontend | 0.41 |
| `ResetPassword` component | 0.33 |
| `/reset-password` page | 0.26 |

It stops below 0.05 or after 12 steps.

## How is the graph cached?

A pull request needs two graphs. The one for the commit where its branch split off can come from the GitHub Actions cache. The one for its latest commit is always built new.

- **Saved** on each push to the default branch, as a compressed file. Pull request runs can only read this cache.
- **Never outdated:** the key covers the commit, ChangeRipple's own code, and the settings that affect the graph.
- **If it is missing,** it is built again during the run, with the same result. That happens when GitHub deletes an entry unused for 7 days, or after an update of ChangeRipple. It costs seconds for small projects, and about 3.5 minutes for Django.

A scheduled job could keep the graph ready. We left it out on 1 Jan 2027: it would save only seconds for most projects, and covers only the latest commit of the default branch.

The run's summary under *Actions* shows whether the cache was used, as "Graph of the base commit".

## How is the risk score calculated?

Five factors are added up, to at most 100. The rules are fixed, and the AI can't change the result.

| Factor | How it is measured | Demo | Max |
|---|---|---|---|
| Change type | The most serious edit: 25 for deleting something or changing how it is called (10 if nothing uses it), 17.5 for a rename (10 if nothing uses it), 15 for a changed body, 5 for new code | 15.0 | 25 |
| Reach | The strengths of all affected code added up, here 7.6. Points rise quickly, then level off, with the maximum at 50 | 13.7 | 25 |
| Test gap | The share of changed and affected code that no test leads to, here 5 of 22 | 4.5 | 20 |
| Exposure | Half for affected routes and pages (in full from 8), half for writing to a database table. Anything in `critical_features` gets all 15 | 11.2 | 15 |
| History | The last year of the worst changed file: half for commits (in full from 20), half for bug fixes (in full from 5) | 0.4 | 15 |

Together that is 45. **Low** is below 35, **medium** 35 to 64, and **high** 65 or more. Changes to test files add no points.

**It isn't a probability, and isn't shown to predict damage.** With 83 injected faults in two projects, it hardly tracked how many tests failed (correlations of 0.11 and 0.01, see the [results](../evaluation/results/phase-2.md)). Low doesn't mean safe. Use it to decide how closely to look.

**Analysis confidence** is separate. It says how complete the analysis was, and doesn't change the score.
