---
name: lean-run
description: >
  Keeps long agent runs from filling their context: search before reading, send
  big output to files, and record one line per check. Used by reviewer-qa and
  the debugger.
---

# Lean run

- Search first, then read 40 to 80 lines around the hit. Don't re-read a file you already have.
- Send large output to your scratch folder and grep it. From tests, read the summary and the failures only.
- Browser scripts print console errors, failed responses and the one fact being checked. Never print page HTML.
- Take screenshots as evidence, not to find your way around.
- After each check, write one line: the check, the result and the evidence path. Build the report from those lines.
- Run independent checks at the same time, unless they share the app or its data.
- Report the verdict first. Quote the shortest line that proves each finding. Don't recap the work.
