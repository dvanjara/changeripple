# Run ChangeRipple on your computer

The command line gives the same score, affected code and tests as the GitHub action. It needs no Docker, WSL, GitHub token or AI key, and changes nothing on GitHub.

**You need a local clone of both:** ChangeRipple itself, and the repository to analyse. It reads commits from that clone's git data, never runs its code, and doesn't need its packages installed.

## 1. Install once

You need git, [uv](https://docs.astral.sh/uv/) and Node.js 24 or later. uv installs Python for you.

```
git clone https://github.com/dvanjara/changeripple.git
cd changeripple
uv run scripts/dev.py setup
```

Run all commands below in this folder. They work in PowerShell and in Bash.

## 2. Test a pull request

This uses the demo. For your own, change the address and the number `1`.

```
git clone https://github.com/dvanjara/changeripple-demo.git ../changeripple-demo
git -C ../changeripple-demo fetch origin pull/1/head:pr-1
uv run --project backend changeripple analyze ../changeripple-demo --base origin/main --head pr-1
```

The demo gives "MEDIUM, 45 of 100", as on GitHub. This also works for pull requests from forks. If the pull request gets new commits, add `--force` to the `fetch` command and run both again.

## 3. Test your own branch before you push

Commit your work first, because **only committed code is read**. Then, with your branch checked out:

```
uv run --project backend changeripple analyze ../my-repo --base main
```

If it says "Not assessed", check that the change is committed, and that it includes Python or JavaScript/TypeScript code.

## Useful options

| Option | What it does |
|---|---|
| `--format markdown` | Prints the pull request comment, without the interactive map's link and the AI explanation |
| `--format json` | Prints everything, for use in other tools |
| `--graphs ../graphs` | Keeps graphs in that folder, so that the next run is faster |
| `--coverage FILE` | Also uses a test coverage report to choose tests |

To see why something is affected, copy two IDs from the output:

```
uv run --project backend changeripple explain-path ../changeripple-demo --commit pr-1 --from "frontend/src/routes/reset-password.tsx#/reset-password:page" --to "backend/app/crud.py#update_user:function"
```

## What differs from GitHub

- Nothing is posted. You only get the output in your terminal.
- There is no AI explanation.
- Settings still come from `.changeripple.yml` on the base branch, not from your branch.
- The commands that start with `changeripple action` are for the GitHub workflow. You don't need them.
