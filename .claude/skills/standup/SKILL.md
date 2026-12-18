---
name: standup
description: Give a read-only brief of this project's Folio tickets, blockers, open channel items, pending git work and a suggested next task.
---

# Standup

This workflow only reads and summarises.

1. Read the plans in `folio/plans/`. Lead with blocked tickets and work in progress, then planned tickets. Use each plan's phase, unticked steps and next action.
2. Run `python3 folio/folio.py open` for unanswered questions and handoffs, and `python3 folio/folio.py show <TICKET>` for recent entries on active tickets.
3. Read the latest handoff with `recent --wraps-only` from the memory tool in `context/README.md`, if there is one.
4. Run `git status --short --branch` and `git log --oneline -5`. Report uncommitted or unpushed work.
5. Return four short sections: **Tickets**, **Blockers and open questions**, **Recent work** and **Suggested focus**. Say so if a plan looks out of date against the code or git history.
