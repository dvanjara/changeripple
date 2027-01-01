# Set up ChangeRipple in a repository

A checklist with everything to add. Steps 1 and 2 are enough for the comment, the score, the maps and the tests. The rest is optional.

## What you need

- A repository on GitHub.com, and the right to push to its default branch
- GitHub Actions turned on. If your organisation only allows chosen actions, it must allow `dvanjara/changeripple`, `astral-sh/setup-uv`, and GitHub's own `actions/*`
- For secrets, variables and the AI consent: a repository admin

You need no server, Docker, database or token. GitHub gives each run its own token.

## Checklist

| What | Name | Where | Needed for |
|---|---|---|---|
| Workflow file | `changeripple.yml` | `.github/workflows/` | everything |
| Workflow file | `changeripple-trigger.yml` | `.github/workflows/` | everything |
| Settings file | `.changeripple.yml` | top folder | the AI, or other settings |
| Secret | `LLM_API_KEY` | Settings → Secrets and variables → Actions → **Secrets** | the AI |
| Variable | `LLM_ENABLED` = `true` | same page, **Variables** | the AI |
| Variable | `LLM_MODEL` = `openai/gpt-6.1-terra` | same | the AI |
| Variable | `LLM_ALLOWED_MODELS` = `openai/gpt-6.1-terra` | same | the AI |
| Variable | `LLM_RUN_LIMIT_USD`, for example `0.10` | same | optional limit for one run |

All files go on the default branch.

## 1. Add the two workflow files

The templates are [changeripple.yml](../examples/changeripple.yml) and [changeripple-trigger.yml](../examples/changeripple-trigger.yml). The commands under [Set up](../README.md#set-up) download both and fill in the version.

To copy them by hand instead, replace `COMMIT` in the three `uses:` lines of `changeripple.yml` with the full commit shown on the [release page](https://github.com/dvanjara/changeripple/releases).

If your default branch isn't `main`, change it under `push:` in `changeripple.yml`.

## 2. Commit, push and check

Commit both files to the default branch and push. Under *Actions*, a *ChangeRipple* run builds the first graph. Then open a pull request, or push to an open one. The comment appears after about a minute.

## 3. Settings (optional)

Copy [changeripple-settings.yml](../examples/changeripple-settings.yml) to `.changeripple.yml` in the top folder, and turn on the lines you need.

## 4. AI explanation (optional, costs money)

Read what is sent under [AI explanation](../README.md#ai-explanation-optional) first.

1. Create an OpenRouter key with a daily spending limit.
2. Add the secret and the variables from the checklist, on the website or with the [GitHub CLI](https://cli.github.com/). The first command asks for the key, so that it doesn't end up in your command history:

   ```
   gh secret set LLM_API_KEY -R OWNER/REPO
   gh variable set LLM_ENABLED -R OWNER/REPO --body true
   gh variable set LLM_MODEL -R OWNER/REPO --body openai/gpt-6.1-terra
   gh variable set LLM_ALLOWED_MODELS -R OWNER/REPO --body openai/gpt-6.1-terra
   ```

3. Add `ai_approved_by: YOUR-GITHUB-NAME` to `.changeripple.yml`. Without an admin's name there, nothing is sent.

To turn the AI off again, set `LLM_ENABLED` to `false`.

## Private repositories

- Runs use your Actions minutes.
- The link to the interactive map holds names and file paths. Anyone who gets the link can read them. To leave it out, add `map-page: ""` under `with:` of the publish step.

If something doesn't work, see [If no comment appears](../README.md#if-no-comment-appears).
