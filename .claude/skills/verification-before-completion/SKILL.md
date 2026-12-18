---
name: verification-before-completion
description: >
  Use before saying work is done, fixed, passing or broken, before a commit or
  merge, and before a review verdict or root cause. Run the check, read its
  output, then make the claim.
---

> Condensed from https://github.com/obra/superpowers,
> `skills/verification-before-completion/SKILL.md` at commit
> `3be5aad3dd2400ef23b15680969f4bcd3b6d7b8b`. Licence: MIT (`LICENSE.txt`).

# Verify before you claim

Before any claim: name the command that proves it, run all of it now, read the output and exit code, then state what it showed. An earlier run, a partial check or another agent's word isn't proof.

| Claim | Evidence |
| --- | --- |
| Checks pass | The `code-guard` checks, run on this commit, with no failures |
| CI passes | `gh pr checks`, for the commit being merged |
| A bug is fixed | The original steps no longer fail |
| A regression test works | It fails without the fix and passes with it |
| An acceptance check passes | The action was done in the running app, and the stored data is right |
| A finding is real | Reproduced twice from a clean start |
| A root cause is found | One probe confirmed it, and the other explanations were ruled out |
| The app has the change | It was deployed or restarted after the last edit |
| A ticket is merged | The pull request shows merged, and CI on `main` passed |

"Should", "probably" and "looks fine" aren't results. Say what you checked, what you inferred and what you didn't check.
