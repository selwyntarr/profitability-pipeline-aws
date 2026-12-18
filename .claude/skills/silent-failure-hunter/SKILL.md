---
name: silent-failure-hunter
description: >
  Read-only check for failures nobody would see: swallowed exceptions, hidden
  fallbacks, dropped records and UI actions that do nothing. Used by
  reviewer-qa on a diff and by the debugger along a failing path.
---

> Condensed from https://github.com/anthropics/claude-plugins-official,
> `plugins/pr-review-toolkit/agents/silent-failure-hunter.md` at commit
> `4ca561fb8532594e7a5faef945e85096fcec0616`. Licence: Apache-2.0 (`LICENSE.txt`).
> Changed: rewritten as a skill for this pipeline.

# Silent failure hunter

Report problems; don't edit. For each error handler, default and fallback in scope, ask what it could hide and who would find out.

Look for:

- empty or broad `except` and `catch` blocks, and handlers that log and carry on when the caller needs to know
- `None`, `0`, `[]` or a default returned on failure. A missing price or fee must become NO_DATA, never a zero that makes a product look profitable
- rows dropped without being counted or sent to the rejects area with a reason
- Lambda batches that report success after some records failed, so nothing is retried or sent to the dead-letter queue
- retries that run out and then continue
- uncertain matches that can still become a BUY
- HTTP 200 responses with an error inside, and failed requests the dashboard doesn't show
- mock data used when a real source fails

For each issue give the location, the severity, what it hides, what the user would see, and the change you recommend.
