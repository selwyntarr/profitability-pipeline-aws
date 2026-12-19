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

## Build board

**Build** at the top of the page opens the board at `#build`: one row per lane with its step, then the tickets next in line and the merged ones. The number beside it is how many lanes are working. Select any ticket to open its plan.

The main session records each step from the main checkout. Each command prints the same board for chat:

```bash
python3 folio/folio.py lane PIPE-T13 --lane 1 --step build --note "37 tests pass"
python3 folio/folio.py lane PIPE-T13 --lane 1 --back 1
python3 folio/folio.py lane PIPE-T13 --lane 1 --step merged --pr 3
python3 folio/folio.py queue PIPE-T5 --after PIPE-T13
python3 folio/folio.py board
```

- The steps are `build`, `cleanup`, `pr`, `review` and `merged`. `--back` returns the ticket to the build step and shows the review round.
- Starting a lane takes the ticket out of the queue. `queue` takes an unmerged ticket out of its lane, for a blocked ticket or a lane change. `merged` frees the lane and needs a pull request number, given then or on an earlier step.
- A note lasts until the ticket changes step.
- The board lives in `build.json`. If that file is damaged, the board says so and the Tickets view still works. Delete it to start an empty board.

## Pipeline page

**Pipeline** at the top of the page opens `#pipeline`: seven steps that follow one real product, a diagram of the pipeline's parts, and tables of its limits, storage and failures. Select a step or a part to read about it. Left and Right move between steps.

The text is fixed and doesn't need the demo running. When the pipeline changes, update `index.html` for the tables and `pipeline.js` for the steps and the diagram. A test checks only that the verdict limits match `config/costs.yml`.

## Grilling sessions

Sessions live in `plans/<TICKET>.grilling/` and open from the list below the channel. The `folio-grill` skill runs a session and records it. Each question is a `##` heading with `### Question`, `### Recommendation` and `### Answer` below it.

## Agent channel

Claude, Codex and Selwyn post to a page per ticket with `folio.py`. See [channel/README.md](channel/README.md).

## What is tracked

The repo is public, so git ignores `plans/`, `build.json` and the channel pages. They exist only on this machine and have no git backup.
