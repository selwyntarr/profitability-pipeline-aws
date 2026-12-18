---
name: vertical-loop
description: >
  Build an Approved Folio ticket through the developer and reviewer-qa loop:
  one branch, worktree and pull request per ticket, merged by reviewer-qa when
  CI and its own checks pass. Use when Selwyn says "vertical loop", "build
  PIPE-T<n>" or "run the loop", and for every code change, small fixes included.
argument-hint: "<ticket, e.g. PIPE-T5>"
---

# Vertical loop

The main session runs the loop. It plans, briefs, relays findings and keeps Folio current. It doesn't write code, and it doesn't merge.

| Agent | Does | Never |
| --- | --- | --- |
| `developer` | Builds one ticket, with tests, and opens the pull request | Merges |
| `reviewer-qa` | Reviews, runs the app, tries to break it, merges on PASS | Edits code |
| `debugger` | Finds the cause after a second failed review | Edits code |

## Before starting

Stop and tell Selwyn if any of these fails.

1. The ticket's phase is Approved. Only Selwyn approves.
2. `main` is up to date with `origin/main`, and its latest CI run passed.
3. The plan can be built as written, and has acceptance checks, including one for bad input or a refused action. If not, fix the plan with Selwyn first. Don't brief around it.
4. `$MAIN/.venv` exists, where `$MAIN` is the main checkout.

Set the phase to Building.

Record every step change on Folio's build board, from the main checkout, with `python3 folio/folio.py lane PIPE-T<n> --lane <n> --step build|cleanup|pr|review|merged`, or `--back <round>` after a failed review. If a ticket is Blocked, move it back with `queue`. Show Selwyn the board it prints.

## Running tickets in parallel

Up to three developers may work at once, on tickets that don't depend on each other and share few files. Tell each one which files the others touch. One reviewer-qa works through the pull requests one at a time, because LocalStack's port and container names are fixed.

## 1. Brief the developer

Create the worktree from the main checkout:

```bash
git fetch origin
git worktree add .claude/worktrees/pipe-t<n> -b pipe-t<n>-<slug> origin/main
```

Folio plans aren't in Git, so a worktree doesn't have them. Put everything the developer needs in the brief:

```
Ticket: PIPE-T<n>. <title>
Main checkout: <absolute path>
Worktree: <absolute path>    Branch: pipe-t<n>-<slug>
Goal and decisions: <quoted from the plan>
Scope: <files or areas>      Out of scope: <...>
Acceptance:
  1. <action> -> <expected result>
  2. <bad input or refused action> -> <expected result>
Tests expected: <rules that need one>
Other tickets in progress: <files they touch, or none>
```

## 2. Clean up, then open the pull request

The developer builds, runs the checks in `code-guard`, commits, and returns a summary. Then:

1. Run `/simplify` on the branch diff from the worktree, and send its suggestions and any `no-comments` findings to the developer to apply.
2. The developer re-runs the checks, pushes the branch and opens the pull request.

## 3. Review

Give `reviewer-qa` the brief, the pull request number and the developer's summary. For a ticket with held-out test data, never put the answers in a developer brief or a review comment.

- **PASS**: no blocker or major findings. Reviewer-qa merges. Minor findings go on the ticket.
- **FAIL**: findings go back to the same developer.

| Failed reviews | Next step |
| --- | --- |
| 1 | The developer fixes it |
| 2 | `debugger` finds the cause, then the developer fixes it |
| 3 | Stop. Set the ticket to Blocked and ask Selwyn |

Continue the same agents with SendMessage so they keep their context. A failed check before review doesn't count as a round.

## Stop straight away when

- the plan is wrong, or the work needs a decision that isn't in it
- it would cost money or touch a real cloud account
- a secret or private detail is in a branch. Stop every ticket, don't push, and tell Selwyn
- something outside the ticket is broken. Propose a new ticket; don't fix it in this one

Set a stopped ticket to Blocked. Other tickets carry on unless they depend on it.

## 4. Close the ticket

1. Check the merge yourself: the pull request is merged and CI on `main` passed.
2. Remove the worktree with `git worktree remove`, and delete the local branch. Don't force either one: if Git refuses, find out why.
3. Tick the steps you verified, post the evidence to the channel and set the phase to Review. Only Selwyn accepts it.
4. Tell Selwyn what changed, the pull request, how many review rounds it took and any minor findings.
