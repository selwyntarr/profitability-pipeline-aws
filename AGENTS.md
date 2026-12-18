# Profitability pipeline workspace

Start with [README.md](README.md) for the architecture and commands. Planned and in-progress work lives in Folio.

## Folio

[Folio](folio/README.md) holds one Markdown plan per ticket in `folio/plans/`, with IDs `PIPE-T1`, `PIPE-T2` and so on. There is no external tracker: the plan's phase is the ticket's status.

- Phases are Planned, Approved, Building, Blocked, Review and Done. Start building only when a ticket is Approved, set it to Building, and set it to Review when it is ready for Selwyn to check.
- Only Selwyn approves or accepts. Post as Selwyn only to record something they said in chat.
- Before working on a ticket, read its plan and its channel page.
- When a step, decision, blocker or next action changes, update the plan file in the same turn. Tick a step only after checking its result.
- Post findings, evidence, decisions, questions and handoffs to the ticket's channel as they happen, using `python3 folio/folio.py entry ...`. The protocol is in [folio/channel/README.md](folio/channel/README.md).
- Write Folio plans, grilling sessions and channel posts with the `humanizer` skill. Keep every fact, number, command and file name exact, and don't reword what Selwyn said or quoted output.
- End every reply with one line, `Channel: …`, naming what you posted, or `Channel: nothing new`.

## When to ask before acting

Sort each request into one of two tiers. When unsure, treat it as complex.

**Simple: do it, then say what you did.** Reading, searching, local tests and linters; small, reversible edits within work Selwyn asked for or approved; keeping Folio plans and the channel current; and the next step of an approved plan.

**Complex: show a plan, then wait for Selwyn's explicit go-ahead.** This covers:

- New features, sources or tools, changes across several files, and changes to a method, design or the scoring model.
- Anything that costs money, uses a real cloud account, or that Selwyn has to run.
- Deleting or overwriting something Selwyn wrote, commits and pushes outside an approved ticket's loop, messages to other people, and anything hard to undo.

The initial request doesn't approve the plan. An approval covers that plan only; ask again if the scope changes.

Write the plan as: **Goal**, **Context** (what you found), **Steps** (one action each, naming files and who runs it), **Risks and cost** (including how to undo it), **Check** (how you'll confirm it worked), and one clear approval **Question**. Skip sections that don't apply. Use text diagrams in the terminal and Mermaid in Folio plans.

## How code gets built

Every code change goes through `vertical-loop`, small fixes included. The main session plans, briefs and tracks. It doesn't write code, but it may edit Folio, docs and agent instructions directly.

- One ticket has one branch, one worktree under `.claude/worktrees/` and one pull request.
- `developer` builds and never merges. `reviewer-qa` reviews, tests and merges, and never edits code or reviews its own work. `debugger` only investigates.
- Run up to three developers and one reviewer-qa at once. Only reviewer-qa runs the full app, one pull request at a time.
- Merge only when CI and reviewer-qa both pass. Never push to `main`, force-push or bypass a check.
- Every GitHub action uses the `selwyntarr` account. Set it per command as in `code-guard` "Pushing", and confirm `gh api user --jq .login` prints `selwyntarr` before posting, pushing or merging anything.
- After a third failed review, set the ticket to Blocked and ask Selwyn. `vertical-loop` lists what stops the loop sooner.
- New code has no comments. Reasons go in the commit or pull request, and outside constraints go in the README.
- Agents report in `caveman` style. Replies to Selwyn, Folio, commits and pull requests stay in plain English.

Approving a ticket lets its agents commit, push its branch, open and comment on its pull request, and merge it under these rules. Changes to these instructions, the agents or CI need Selwyn's approval.

## Carry context forward

- Folio holds current ticket state. [Project memory](context/README.md) holds decision history and session handoffs.
- Use `pipeline-memory` to recall why something was decided, `standup` to start a session and `wrap` to end one.
- On closeout, record what was verified, any open blocker and the next action, with links to evidence.

## Skills

- `folio-grill`: question Selwyn about a ticket's plan and record the session in Folio.
- `standup`: read-only brief of tickets, blockers and pending git work.
- `wrap`: close a session: update Folio, then save a handoff after independent review and Selwyn's approval.
- `pipeline-memory`: search past decisions and sessions.
- `diagnose`: work through a hard bug methodically.
- `vertical-loop`: build an approved ticket through the developer and reviewer-qa loop.
- `code-guard`: diff, commit, check and push rules for every code change.
- `ponytail`: make the smallest change that fully solves the task.
- `no-comments`: review a diff for added comments and one-use helpers.
- `dogfood`: run the full app and test it as a user.
- `systematic-debugging`, `silent-failure-hunter`, `verification-before-completion`, `lean-run`, `caveman`: used by the agents.
- `humanizer`: rewrite AI-sounding prose so it reads naturally, with the facts unchanged.

Skills live in `.claude/skills/`; `.agents/skills` links there for Codex.

## Public repository

This repo is public on GitHub. Folio plans, channel pages and memory notes are gitignored and stay local. Keep credentials, client details, employer names and interview notes out of tracked files, commits and pull requests.
