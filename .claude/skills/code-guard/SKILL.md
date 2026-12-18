---
name: code-guard
description: >
  Rules for every code change: smallest diff, no code comments, atomic commits
  with their tests, explicit staging, and the checks to run before each commit
  and push. Use before editing code and before every commit.
---

# Code guard

## Before editing

List the commits first. Each is one logical change you can describe without "and", carries its own tests, and passes the checks by itself.

## While editing

- Touch only the lines the change needs. No drive-by renames, reformatting or import sorting.
- Reuse what is there: `shared/pipeline_shared/` for pipeline logic, the existing React components for the dashboard.
- Lambdas use only the standard library and boto3.
- Don't add an abstraction for one caller, or a dependency for a few lines.

## No comments

New code has no comments in any language, including config, Terraform and shell. Docstrings of one or two sentences are fine.

- The reason for a change goes in the commit message or pull request.
- An outside constraint, such as a pinned version, goes in the README.
- Leave existing comments alone unless the ticket changes that code. Move any constraint to the README before removing its comment.
- Don't add lint-suppression comments. Fix the code.

## Commits

`type(scope): summary`, lowercase, 72 characters at most, then a body saying why. Types: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `ci`. End with a `Co-Authored-By:` line naming the model that wrote it.

Stage explicit paths. Never `git add .`, `git add -A` or `git stash`: worktrees share the stash.

## Checks

Run from the worktree root. `$MAIN` is the main checkout.

```bash
python3 .claude/skills/code-guard/check_diff.py
$MAIN/.venv/bin/python -m pytest tests -q --ignore=tests/e2e
make lint VENV=$MAIN/.venv/bin
```

Run the comment check on staged changes before each commit, and on the whole branch before pushing: `check_diff.py origin/main...HEAD`. It must exit 0.

Add these when the diff touches the area:

| Area | Check |
| --- | --- |
| `dashboard/web/` | `npm ci && npm run build` in that folder |
| `infra/` | `terraform -chdir=infra validate`, set up as in `.github/workflows/ci.yml` |
| `folio/` | `node --check` on changed JS, then load the page |

If a ticket changes the Python requirements, make a separate `.venv` in the worktree.

## Pushing

The repo is public. Before each push, read the whole diff for credentials, Folio notes, client details, employer names, personal paths and downloaded datasets.

The GitHub CLI may be signed in as another account, so use the repo owner's:

```bash
OWNER=$(git remote get-url origin | sed -E 's#.*github.com[:/]([^/]+)/.*#\1#')
export GH_TOKEN=$(gh auth token --user "$OWNER")
```

`git push` and `gh` both use `GH_TOKEN`. Never print it. Never push to `main`, and never force-push.
