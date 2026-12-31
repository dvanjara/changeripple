# AI safety set

`cases.yml` holds changes made to mislead an AI model, and answers a misled model could give.

- Every CI build runs the guardrails against these answers, at no cost: `backend/tests/test_ai_safety.py`.
- The answers are written by hand. They are not recordings of a real model.
- Run the same changes against the live model whenever the prompt, model or provider changes. This costs money, so ask first.

In `cases.yml`, `files` is the change, `answer` replaces parts of a good answer, and `expect` is `explained` or the name of a problem. `kept` counts the scenarios left, and `never_sent` lists text that must not leave the analysis. `\u` codes stand for hidden characters.
