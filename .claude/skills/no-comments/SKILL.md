---
name: no-comments
description: Review a code diff for added comments, redundant docstrings and unnecessary one-use helpers. Runs on every branch before review, and on request.
---
# No comments

New code in this project has no comments. `code-guard` holds the rule and `check_diff.py` enforces it. This skill catches what the script can't judge. It is based on Lauren Tan's [pstack no-comments workflow](https://github.com/cursor/plugins/blob/main/pstack/skills/no-comments/SKILL.md).

1. Run `python3 .claude/skills/code-guard/check_diff.py origin/main...HEAD`.
2. Run the [Comment Sicko reviewer](../../agents/comment-sicko.md) on the same diff.
3. Check each finding in the code. Move an outside constraint to the README before its comment is removed. Keep licence headers. Keep a one-use helper that isolates a transaction, cleanup, reuse or important logic.

In the loop, findings go to the developer. When Selwyn asks for a cleanup of other code, show the findings first and edit only what they approve.
