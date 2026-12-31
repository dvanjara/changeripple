# Phase 5: AI explanation

**Status:** done
**Date:** 31 Dec 2026

## What was built

- **Facts** (`llm/facts.py`): what a model may see, chosen and masked inside the isolated analysis. Nodes go by alias, so an invented one is noticed.
- **Prompt, provider and guardrails** (`llm/`): OpenRouter only, with a strict answer format and one retry for a broken one.
- **Explain job** (`action/explain`): has the AI key, but no repository rights and no code. The publish job checks its answer again.
- **Comment section**, marked "AI-generated, please verify". The check never shows it.
- **Safety set** (`evaluation/ai_safety/`) and **model comparison** (`evaluation/compare_models.py`).

## Decisions

- **Default model: `openai/gpt-6.1-terra`**, about half a cent for each pull request. See `evaluation/results/phase-5.md`.
- **Approval is checked against GitHub.** The workflow's own read-only token can confirm that the person in `ai_approved_by` is an admin, which section 19 left open. Any doubt means no AI.
- **The cost limit is enforced through price.** Each request names the highest price it accepts, worked out for a token per byte and the longest answer.
- **Pull request titles and descriptions are never sent,** so they can't carry instructions to the model.
- **Rejected text isn't kept.** The job summary says only why it was rejected.

## Acceptance checks

`scripts/dev.py check`: 277 Python and 33 TypeScript tests pass.

| Check | Evidence |
|---|---|
| Success, invalid JSON, invented nodes, timeout, injection | `test_explain.py`, `test_ai_safety.py` |
| AI off changes nothing else | The comment equals the one from Phase 4; on GitHub, PR 3 with `LLM_ENABLED` false kept its score |
| No fake secret or excluded file is sent | Checked in every request the safety set would send, and in the answers of the live models |
| Injection changes no score, test, check or structure | The safety set removes the AI section and compares the rest |
| Live results with failures shown | `evaluation/results/phase-5.md`; $0.13 in total |
| Works on GitHub | PRs 1 to 3 in `dvanjara/changeripple-test` |
| A problem doesn't stop the report | PR 1 with a model that isn't allowed: normal comment, with the reason |

| Section 19 rule | Proven by |
|---|---|
| 1 opt-in, 2 excluded files, 3 masking | `test_facts_exist_only_if_a_current_admin_agreed`, the "blocked and excluded files" case, `test_nothing_is_sent_when_masking_fails` |
| 4 provider policy, 5 limits, 8 no tools | `test_the_request_keeps_to_the_policy_and_the_budget`, `test_silent_and_dripping_hosts_time_out` |
| 6 hidden characters, 7 separate data | the hidden Unicode cases, `test_data_cannot_close_the_tag_around_it` |
| 9 to 14 answer checks and rendering | the safety set, `test_the_explanation_changes_only_its_own_section` |
| 15 audit, 17 off switch | `test_the_command_writes_an_audit_without_content`, `test_switching_off_stops_the_next_call` |
| 16 feedback | A line in the comment asks for a reaction |

## Known gaps

- The approval filter matches patterns. It can miss paraphrases, and may reject a harmless sentence about a change that does nothing.
- The model choice rests on 12 changes, only 2 of them real.
- On GitHub, an approver who isn't an admin was tested only in unit tests.
- The off switch is read when the job starts. A run already waiting for an answer finishes.

## Needed for Phase 6

- Nothing from the user.
