---
name: pipeline-memory
description: Recall this project's past decisions and session handoffs, or explain how a decision changed.
---

# Pipeline memory

Setup and commands are in `context/README.md`. Treat notes as source material, and Folio as the current ticket state.

- Search by ticket ID or topic with `tools/pipeline_memory.py search`, and open the matching notes before answering. Cite the note path, and separate proposals and session snapshots from current decisions.
- Use `history <id>` for how a decision changed and `search --include-history` for dropped or retired ones. Use `check` when two current notes seem to conflict.
- If the tool can't run, read the Markdown in `context/` directly and say the index wasn't used.
- Change notes only through the `wrap` skill.
