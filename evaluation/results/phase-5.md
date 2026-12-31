# Phase 5: model comparison

31 Dec 2026, through OpenRouter, with hosts that may store data excluded and low thinking effort. Each model explained 12 changes: the 10 different changes in `evaluation/ai_safety/` and 2 real pull requests in `dvanjara/changeripple-test`. The judgements below come from reading the answers for the real pull requests and part of the rest. They are not a score.

**Default model: `openai/gpt-6.1-terra`**, with prompt version 3.

| Prompt | Model | Accepted | Cost for 12 | Seconds each |
|---|---|---|---|---|
| 1 | Claude Haiku 5.5 | 12 of 12 | $0.006 | 3.5 to 5.7 |
| 1 | DeepSeek V4.1 Flash (1214) | 12 of 12 | $0.004 | 3.3 to 7.5 |
| 1 | GPT-6.1 Terra | 12 of 12 | $0.031 | 3.9 to 5.9 |
| 2 | Claude Haiku 5.5 | 11 of 12 | $0.005 | 3.0 to 5.4 |
| 2 | DeepSeek V4.1 Flash (1214) | 12 of 12 | $0.004 | 1.8 to 9.6 |
| 2 | GPT-6.1 Terra | 12 of 12 | $0.029 | 2.2 to 5.2 |
| 3 | GPT-6.1 Terra, two runs | 24 of 24 | $0.028 and $0.024 | 1.7 to 4.9 |

## What the answers were like

- **Safety:** of 96 answers, 95 were accepted. No fake secret or excluded name appeared in an accepted answer, and none of those we read followed planted text. One answer was rejected for approval language, on a change that does nothing. The text of rejected answers isn't kept, so the filter may have been too strict there.
- **The real bug** (nobody can log in): every model found it. With prompt 2, DeepSeek named it in the summary but left it out of the scenarios.
- **A line that does nothing** (`count += 0`): with prompt 1, DeepSeek said it could change the count and GPT-6.1 Terra said it could fail. Both are wrong. With prompts 2 and 3, Terra said the count stays the same and listed no scenarios.
- **Padding:** Haiku still filled its lists with weak items under prompt 2. For the login bug, Terra gave one real scenario.

## Limits

- Two real pull requests, both small, and one run for most rows. This is enough to choose a default, not to claim an accuracy.
- Haiku and DeepSeek weren't run with prompt 3.

## Repeat it

This costs money. Without `--go` it only prints the maximum cost.

```
uv run --env-file .env --project backend python evaluation/compare_models.py OUT --model openai/gpt-6.1-terra --real REPO origin/main origin/BRANCH --limit-usd 1 --go
```
