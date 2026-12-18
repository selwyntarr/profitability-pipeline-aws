---
name: dogfood
description: >
  Run this project's full pipeline and dashboard and test it as a user, with
  evidence for every finding. Used by reviewer-qa, and when asked to
  "dogfood", "bug hunt" or "exploratory test". Never edits code.
---

> Adapted from https://github.com/vercel-labs/agent-browser,
> `skill-data/dogfood/SKILL.md` at commit
> `8c15ff9f71ae60c7e99e66afe1e2d4b9bf414fe2`. Licence: Apache-2.0 (`LICENSE.txt`).
> Changed: rewritten for this pipeline, with Python Playwright.

# Dogfood

Keep scripts, logs and screenshots in one scratch folder outside the repo.

## Start the app

Only one copy can run, because LocalStack's port and container names are fixed.

1. Run `docker info`. If Docker is down, report BLOCKED. Don't start it yourself.
2. Run `docker ps -a --filter name=profit-`. If anything is listed, someone else owns it: report BLOCKED. Don't stop or reuse it.
3. Work in the pull request's worktree. The Makefile expects `.venv` and `.env` there, so link the main checkout's environment with `ln -s $MAIN/.venv .venv` and copy `.env.example` to `.env`. Never copy or read the real `.env`.
4. Run `make demo`, with output saved to a file. It prepares the data before the mocks start, and `make deploy` packages the Lambdas itself.
5. Wait for the data to arrive, not for a fixed time. `make stats` shows the counts.

Start the dashboard API and web server with the commands under `dashboard:` in the Makefile, in the background, and note their process ids.

## Test

For the browser, make a virtual environment in the scratch folder, install `playwright` there and launch Chrome with `channel="chrome"`. Collect console errors, page errors and responses of 400 or above in every script.

1. Do each acceptance check the way a user would, and check what is visible.
2. Confirm the data behind it: the S3 object, the DynamoDB item or the API response.
3. After each action, check the Lambda logs, the rejects area and the dead-letter queues.
4. Push the edges that fit the change:
   - missing, renamed or reordered columns; bad encodings; empty files; corrupt attachments
   - duplicate products, duplicate deliveries and the same file twice
   - zero, negative, missing or text prices; mixed currencies and units
   - a source that is down, slow, rate limited or refuses the key
   - searches with no results, double clicks, refresh halfway, and a 390 by 844 screen

Reproduce every finding twice, and save its steps, its evidence and the decisive log line as you go.

## Stop the app

Stop only what you started: the process ids you noted, then `make down` in the same worktree. Remove the `.venv` link afterwards. `make down` deletes the LocalStack data, so never run it against a copy you didn't start.
