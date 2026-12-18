---
name: systematic-debugging
description: >
  Root-cause-first debugging that ends in a proposed fix, not an edit. Used by
  the debugger agent on review findings that a first fix didn't solve.
---

> Condensed from https://github.com/obra/superpowers,
> `skills/systematic-debugging/SKILL.md` at commit
> `bb92a77741419a4ab5f06e711a283343f1ada0c3`. Licence: MIT (`LICENSE.txt`).
> Changed: the last phase proposes a fix and doesn't apply it.

# Systematic debugging

No fix without a root cause. `diagnose` covers building a fast way to reproduce the bug; this covers finding the cause and handing over the fix.

## 1. Find where it breaks

1. Read the whole error and stack trace.
2. Reproduce it twice.
3. Check what changed: `git log` and `git diff origin/main...HEAD`. Read the failed fix and work out why it didn't hold.
4. Follow the data across each boundary and find the first place it is wrong:

   ```
   source -> S3 raw -> ingest Lambda -> DynamoDB products -> stream
     -> profitability Lambda -> DynamoDB profitability -> FastAPI -> React
   ```

   Look at S3 objects and rejects, DynamoDB items, queue depths including the dead-letter queues, Lambda logs and API responses.
5. Trace a bad value back to where it starts. The fix belongs there.

## 2. Compare

Find similar code that works and list every difference.

## 3. Test explanations

Rank three to five explanations, each with a prediction that could prove it wrong. Test one at a time, with the smallest probe, on a scratch copy. After three wrong explanations, stop and question the design.

## 4. Propose the fix

Give the root cause with `file:line`, one change at the source, a regression test that fails on the current code, the commands that will prove the fix, and what you confirmed versus inferred.
