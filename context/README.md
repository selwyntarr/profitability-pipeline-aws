# Project memory

An Obsidian vault of project, decision and session notes. Folio holds current ticket state; this vault holds the history and the reasons. Git ignores the notes because the repo is public.

## Recall

Set up once from the repo root, then search:

```bash
python3 -m venv context/.cache/venv
context/.cache/venv/bin/python -m pip install -r tools/requirements-memory.txt

context/.cache/venv/bin/python tools/pipeline_memory.py check
context/.cache/venv/bin/python tools/pipeline_memory.py search PIPE-T2
context/.cache/venv/bin/python tools/pipeline_memory.py history <decision-id>
context/.cache/venv/bin/python tools/pipeline_memory.py recent
```

`search --include-history` adds superseded and dropped notes. The SQLite index rebuilds itself when notes change.

## Notes

- The `id` property must match the filename. Every note needs `title`, `project: pipeline`, `recorded` and `effective`. Decisions and sessions also need `source`.
- Optional properties: `ticket`, `topic`, `aliases`, `related` and `supersedes`. Links are quoted Obsidian links to note IDs.
- A new decision retires an old one through `supersedes`. A dropped decision needs `status: dropped`, `dropped` and `drop_reason`.

## Reviewed closeout

The `wrap` skill stages a batch as JSON in `context/.cache/`, with a `records` array of `path` and `content`. Exactly one record is a session note with `wrap: true` and a `wrapped_at` timestamp with timezone. After the `pipeline-memory-qa` reviewer passes it and Selwyn approves:

```bash
context/.cache/venv/bin/python tools/pipeline_wrap.py prepare context/.cache/draft.json > context/.cache/prepared.json
context/.cache/venv/bin/python tools/pipeline_wrap.py apply context/.cache/prepared.json context/.cache/review.json --approved
context/.cache/venv/bin/python tools/pipeline_memory.py check
```

If a write is interrupted, resume with the same prepared and reviewed batch.

## Startup

`tools/session_start.py` runs at session start for Claude and Codex and points to the latest handoff.
