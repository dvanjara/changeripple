---
name: finish-phase
description: Close a build phase of PLAN.md. Verifies its acceptance checks, writes the phase note and updates related files. Use when a phase's work is finished or the user asks to close, verify or mark a phase done.
---

1. Run `uv run scripts/dev.py check`. Everything must pass.
2. Go through every item under the phase's "Accept when" in `PLAN.md`, and its "Still to check" items. Prove each one with a command or test, not by reading code.
3. Write `docs/phases/phase-<n>.md`: status, what was built, decisions and reasons, a result with evidence for each acceptance check, known gaps, and what the next phase needs.
4. Update what the phase made out of date: `PLAN.md`, `README.md`, `CLAUDE.md`, `.env.example`, CI and Claude memory.
5. Mark the phase in the "Progress" list of `PLAN.md`. Use "Done" only if every check passed. Otherwise write "Open" and name what is missing.
6. Report the result to the user, failures first. Don't start the next phase if a check is open, unless the user agrees.
