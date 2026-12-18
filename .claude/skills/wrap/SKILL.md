---
name: wrap
description: Close out a work session on this project. Update Folio, have a read-only reviewer check the exact handoff, and save it to project memory after Selwyn approves.
---

# Wrap

1. **Capture the whole session.** Cover what was asked and approved, what changed, verified results, decisions, blockers and the next step. Check claims against `git status`, the diff and test output. If earlier turns are unavailable, say what is missing. Leave credentials out.
2. **Update Folio.** Bring each affected plan and its channel up to date. Close finished questions and handoffs with `--re N`. Make the next action specific enough to start from cold.
3. **Stage the handoff.** Draft one session note with `wrap: true`, a quoted `wrapped_at` timestamp with offset and a short "Start next session" section. Add decision notes only for choices worth remembering. Prepare the batch with the commands in `context/README.md`.
4. **Get independent QA.** Give the prepared batch and evidence to the `pipeline-memory-qa` subagent. Save its digest and verdicts as `context/.cache/review.json`. Any change to the batch needs a fresh review. If it's unavailable or anything isn't PASS, keep the draft pending and tell Selwyn. Your own review can't replace it.
5. **Get approval and save.** Show Selwyn the reviewed summary, decision changes and gaps, and wait for an explicit go-ahead on that batch. Then run `apply` and `check`.

Report the handoff path, tickets updated, QA result, blockers and any uncommitted work. Commit or push only if Selwyn asks.
