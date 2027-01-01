# Demo script

About five minutes. Uses [pull request 1](https://github.com/dvanjara/changeripple-demo/pull/1) of the demo repository, a copy of the Full Stack FastAPI Template.

**The story:** a developer shortens the shared function `update_user`. The new code looks fine, but it no longer saves changed passwords.

1. **The change.** Open *Files changed*. Seven lines become one. Ask: what would you test? Most people say "editing a user".
2. **The comment.** Back to *Conversation*. Medium risk, 45 of 100: one function changed, 25 more affected, 19 tests to run.
3. **The surprise.** In the impact map, follow the arrows from `update_user` to `reset_password`, its route, and the **reset-password page**.
4. **The interactive map.** Open the link under the map (Ctrl+click for a new tab). Search for `/reset-password`, choose it, and show *How the change gets here*. Then open the code from there.
5. **The tests.** Show the two commands under *Tests to run*. Run them, or show the results below.
6. **The explanation.** Open *AI explanation*. It is marked as AI-generated, and can't change the score. It names the mistake: the new password is no longer saved.
7. **The limits.** The score is a summary of rules, not a probability, and the check never blocks a merge.

## Results of the suggested commands

Run exactly as printed in the comment, on 1 January 2027:

| Command | Original code | With the bug |
|---|---|---|
| `pytest` with four files | 57 passed | 2 failed, 9 errors, 46 passed. First: `test_update_user`, the top recommendation |
| `npx playwright test tests/reset-password.spec.ts` | 7 passed | 1 failed: "User can reset password successfully using the link" |

To repeat, inside WSL as root, with the comment saved to a file (about three minutes):

```
evaluation/demo-tests/pull-request.sh /mnt/d/changeripple-demo/changeripple-demo main simplify-user-update COMMENT_FILE
```

## If something fails live

- GitHub is slow: the comment from the last run stays on the pull request.
- The small map doesn't load: use the interactive one, which doesn't need GitHub.
- No network: there is no recorded video. Use the results above and the picture in `docs/images/interactive-map.png`.
