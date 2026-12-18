---
name: folio-grill
description: Question Selwyn about a pipeline ticket's plan one decision at a time and record the session in Folio. Use when they want to stress-test or get grilled on a Folio ticket or plan in this project.
---

# Folio grilling session

1. Read the ticket's plan in `folio/plans/<TICKET>.md`, its channel page and any earlier sessions. If no ticket is named, infer it from the conversation or ask.
2. Work down the decision tree, settling decisions that others depend on first. Ask one question at a time and give your recommended answer. If the codebase can answer a question, look there instead of asking.
3. Record each question in `folio/plans/<TICKET>.grilling/<YYYY-MM-DD>-<short-slug>.md` (lowercase letters, digits and hyphens). Write the actual answer once it is given; use `Pending.` until then.

   ```markdown
   ---
   title: "Session title"
   date: "YYYY-MM-DD"
   ---

   ## Question 1

   ### Question

   ### Recommendation

   ### Answer
   ```

4. Carry any answer that changes the work into the ticket's plan, and post it as a `decision` in the channel.
5. Stop when the open decisions are settled or Selwyn ends the session. Summarise what was decided and what is still pending.
