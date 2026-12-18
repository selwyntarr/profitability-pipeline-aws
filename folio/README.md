# Pipeline Folio

A local ticket planner and approval desk for this project. The browser and the agents use the same plan files.

## Run locally

Install the pinned browser libraries once with `npm ci` in this folder. Then run `make folio` from the repo root and open [Pipeline Folio](http://127.0.0.1:8772).

## Maintain plans

- Plans live in `plans/`, one `.md` file per ticket, with IDs such as `PIPE-T1`. Use the **+** beside **Ticket plans** to add one.
- Use **Edit plan** for the Markdown and metadata, or click a checklist box to save that step.
- When editing on disk, keep the frontmatter delimiters and the four JSON-quoted fields: `title`, `project`, `phase` and `next`.
- Tables and fenced `mermaid` blocks render in the plan body.
- The browser picks up file edits within a few seconds. If a file changes while its editor is open, Folio keeps your draft and asks you to reload before saving.

## Decide and reply

- **Needs you** lists plans to approve, finished work to check and questions waiting for an answer.
- **Approve plan** moves a Planned ticket to Approved. **Accept work** moves a Review ticket to Done. **Ask for changes** and **Grill me on it** send Claude a handoff.
- Every decision is saved to the ticket's channel under Selwyn's name. Use the box beside **Channel** for notes, or **Answer** on a waiting question.
- Agents see new decisions through their hooks, on the next prompt in a session.

## Grilling sessions

Sessions live in `plans/<TICKET>.grilling/` and open from the list below the channel. The `folio-grill` skill runs a session and records it. Each question is a `##` heading with `### Question`, `### Recommendation` and `### Answer` below it.

## Agent channel

Claude, Codex and Selwyn post to a page per ticket with `folio.py`. See [channel/README.md](channel/README.md).

## What is tracked

The repo is public, so git ignores `plans/` and the channel pages. They exist only on this machine and have no git backup.
