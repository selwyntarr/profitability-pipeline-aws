#!/usr/bin/env python3
"""Search and validate the pipeline project's Obsidian notes with a disposable SQLite index."""

import argparse
import fcntl
import hashlib
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
COLLECTIONS = {"Projects": "project", "Decisions": "decision", "Sessions": "session"}
SCHEMA_VERSION = 3


class UniqueKeysLoader(yaml.SafeLoader):
    """Reject ambiguous metadata instead of silently keeping the final key."""


def unique_mapping(loader, node):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, str) or key in mapping:
            raise ValueError(f"invalid or duplicate property {key!r}")
        mapping[key] = loader.construct_object(value_node)
    return mapping


UniqueKeysLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping
)


def source_paths(vault):
    return sorted(
        path
        for folder in COLLECTIONS
        for path in (vault / folder).rglob("*.md")
        if not path.is_symlink() and path.resolve().is_relative_to(vault)
    )


def read_sources(vault):
    return {path.relative_to(vault).as_posix(): path.read_bytes() for path in source_paths(vault)}


def iso_day(value):
    return date.fromisoformat(str(value)).isoformat()


def parse_note(path, raw):
    parts = re.split(r"^---[ \t]*\r?$", raw.decode("utf-8-sig"), maxsplit=2, flags=re.M)
    if len(parts) != 3 or parts[0].strip():
        raise ValueError("missing YAML frontmatter")
    meta = yaml.load(parts[1], Loader=UniqueKeysLoader)
    if not isinstance(meta, dict):
        raise ValueError("frontmatter must be a mapping")
    for key in ("id", "title", "project"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise ValueError(f"missing or invalid {key}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", meta["id"]):
        raise ValueError("invalid stable ID")
    if Path(path).stem != meta["id"]:
        raise ValueError("filename must match the stable ID; edit the title property to rename")
    kind = COLLECTIONS[path.split("/", maxsplit=1)[0]]
    status = meta.get("status", "active")
    if status not in {"active", "proposed", "dropped", "parked"}:
        raise ValueError(f"unsupported status {status!r}")
    if (status == "parked" and kind != "project") or (status == "dropped" and kind != "decision"):
        raise ValueError(f"{status} is invalid for {kind} records")
    for key in ("related", "supersedes", "aliases"):
        value = meta.get(key, [])
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"{key} must be a list of strings")
        parsed = [item.strip() for item in value]
        if key != "aliases":
            parsed = [
                item.removeprefix("[[").removesuffix("]]").split("|", 1)[0]
                for item in parsed
            ]
        if any(not item for item in parsed) or len(parsed) != len(set(parsed)):
            raise ValueError(f"{key} contains an empty or duplicate value")
        meta[key] = parsed
    if meta["supersedes"] and kind != "decision":
        raise ValueError("only decisions can supersede other decisions")
    recorded = iso_day(meta["recorded"])
    effective = iso_day(meta.get("effective", recorded))
    dropped = iso_day(meta["dropped"]) if "dropped" in meta else None
    dropped_recorded = iso_day(meta.get("dropped_recorded", recorded)) if dropped else None
    if status == "dropped" and (dropped is None or dropped < effective or not meta.get("drop_reason")):
        raise ValueError("a dropped decision needs a valid dropped date and drop_reason")
    if status != "dropped" and dropped is not None:
        raise ValueError("a dropped date requires dropped status")
    if dropped_recorded and dropped_recorded < recorded:
        raise ValueError("the drop cannot have been recorded before the decision")
    if kind in {"decision", "session"} and not meta.get("source"):
        raise ValueError("missing source")
    if meta.get("wrap") is True:
        wrapped_at = datetime.fromisoformat(str(meta.get("wrapped_at", "")))
        if kind != "session" or wrapped_at.utcoffset() is None:
            raise ValueError("a wrap must be a session with a wrapped_at timestamp and timezone")
        meta["wrapped_at"] = wrapped_at.isoformat()
    return {
        **meta,
        "kind": kind,
        "status": status,
        "recorded": recorded,
        "effective": effective,
        "dropped": dropped,
        "dropped_recorded": dropped_recorded,
        "ticket": str(meta.get("ticket", "")),
        "topic": str(meta.get("topic", "")),
        "path": path,
        "body": parts[2].strip(),
    }


def validate(sources):
    records = {}
    errors = []
    for path, raw in sources.items():
        try:
            note = parse_note(path, raw)
            if note["id"] in records:
                raise ValueError(f"duplicate ID {note['id']}")
            records[note["id"]] = note
        except (KeyError, ValueError, yaml.YAMLError) as exc:
            errors.append(f"{path}: {exc}")
    for note in records.values():
        for relation in ("related", "supersedes"):
            for target in note[relation]:
                other = records.get(target)
                if other is None:
                    errors.append(f"{note['path']}: unknown {relation} ID {target}")
                elif relation == "supersedes" and (
                    target == note["id"]
                    or other["kind"] != "decision"
                    or other["project"] != note["project"]
                    or other["effective"] > note["effective"]
                ):
                    errors.append(f"{note['path']}: invalid supersession of {target}")
    visited = set()
    visiting = set()

    def check_cycle(note_id):
        if note_id in visiting:
            errors.append(f"supersession cycle at {note_id}")
        elif note_id not in visited and note_id in records:
            visiting.add(note_id)
            for target in records[note_id]["supersedes"]:
                check_cycle(target)
            visiting.remove(note_id)
            visited.add(note_id)

    for note_id in records:
        check_cycle(note_id)
    if errors:
        raise ValueError("\n".join(errors))
    return records


def refresh(vault):
    cache = vault / ".cache"
    cache.mkdir(exist_ok=True)
    index = cache / "memory.sqlite"
    with (cache / "refresh.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (cache / "wrap-pending.json").exists():
            raise ValueError("a wrap write was interrupted; resume the reviewed batch before rebuilding")
        sources = read_sources(vault)
        digest = hashlib.sha256()
        for path, body in sources.items():
            digest.update(path.encode() + b"\0" + hashlib.sha256(body).digest())
        signature = digest.hexdigest()
        with sqlite3.connect(index) as db:
            db.execute("CREATE TABLE IF NOT EXISTS metadata (version INTEGER, signature TEXT)")
            if db.execute("SELECT version, signature FROM metadata").fetchone() == (
                SCHEMA_VERSION,
                signature,
            ):
                return index
            records = validate(sources)
            db.execute("BEGIN IMMEDIATE")
            db.execute("DROP TABLE IF EXISTS notes")
            db.execute("DROP TABLE IF EXISTS search")
            db.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            db.execute("CREATE VIRTUAL TABLE search USING fts5(id UNINDEXED, title, keywords, body)")
            for note in records.values():
                keywords = " ".join([note["id"], note["project"], note["ticket"], *note["aliases"]])
                db.execute("INSERT INTO notes VALUES (?, ?)", (note["id"], json.dumps(note)))
                db.execute(
                    "INSERT INTO search VALUES (?, ?, ?, ?)",
                    (note["id"], note["title"], keywords, note["body"]),
                )
            if read_sources(vault) != sources:
                raise ValueError("notes changed during indexing; retry the query")
            db.execute("DELETE FROM metadata")
            db.execute("INSERT INTO metadata VALUES (?, ?)", (SCHEMA_VERSION, signature))
    return index


def records_at(records, effective, known):
    visible = {
        note_id: note for note_id, note in records.items()
        if note["effective"] <= effective and note["recorded"] <= known
    }
    superseded = {
        target for note in visible.values()
        if note["status"] != "proposed"
        for target in note["supersedes"]
    }
    for note_id, note in visible.items():
        state = note["status"]
        if state == "dropped" and (
            note["dropped"] > effective or note["dropped_recorded"] > known
        ):
            state = "active"
        if note_id in superseded:
            state = "superseded"
        note["state"] = state
    return visible


def search(db, records, args):
    terms = re.findall(r"[^\W_]+(?:-[^\W_]+)*", args.query)[:24]
    if not terms:
        raise ValueError("enter at least one search term")
    phrase = " OR ".join(f'"{term}"' for term in terms)
    candidates = [
        note_id for note_id, note in records.items()
        if (not args.project or note["project"] == args.project)
        and (args.include_history or note["state"] not in {"superseded", "dropped"})
    ]
    if not candidates:
        return []
    rows = db.execute(
        """SELECT id, snippet(search, 3, '[', ']', ' … ', 28)
           FROM search
           WHERE search MATCH ? AND id IN (SELECT value FROM json_each(?))
           ORDER BY bm25(search, 0, 5, 7, 1), id LIMIT ?""",
        (phrase, json.dumps(candidates), args.limit),
    )
    return [{**records[note_id], "snippet": snippet} for note_id, snippet in rows]


def history(records, note_id):
    if note_id not in records:
        raise ValueError(f"record {note_id!r} is unavailable for these dates")
    neighbors = defaultdict(set)
    for note in records.values():
        for target in note["supersedes"]:
            if target in records:
                neighbors[note["id"]].add(target)
                neighbors[target].add(note["id"])
    pending = [note_id]
    visited = {note_id}
    while pending:
        for neighbor in neighbors[pending.pop()] - visited:
            visited.add(neighbor)
            pending.append(neighbor)
    return sorted((records[item] for item in visited), key=lambda note: (note["effective"], note["id"]))


def conflicts(records):
    groups = defaultdict(list)
    for note in records.values():
        if note["kind"] == "decision" and note["state"] == "active" and note["topic"]:
            groups[(note["project"], note["topic"])].append(note["id"])
    return [
        {"project": project, "topic": topic, "ids": sorted(ids)}
        for (project, topic), ids in sorted(groups.items()) if len(ids) > 1
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=ROOT / "context")
    parser.add_argument("--as-of", type=iso_day, default=date.today().isoformat())
    parser.add_argument("--known-at", type=iso_day, default=date.today().isoformat())
    commands = parser.add_subparsers(dest="command", required=True)
    lookup = commands.add_parser("search")
    lookup.add_argument("query")
    lookup.add_argument("--project")
    lookup.add_argument("--limit", type=int, choices=range(1, 51), default=8, metavar="1-50")
    lookup.add_argument("--include-history", action="store_true")
    chain = commands.add_parser("history")
    chain.add_argument("id")
    recent = commands.add_parser("recent")
    recent.add_argument("--project")
    recent.add_argument("--wraps-only", action="store_true")
    commands.add_parser("check")
    args = parser.parse_args()
    try:
        vault = args.vault.resolve(strict=True)
        with sqlite3.connect(refresh(vault)) as db:
            notes = {key: json.loads(value) for key, value in db.execute("SELECT id, data FROM notes")}
            visible = records_at(notes, args.as_of, args.known_at)
            if args.command == "search":
                result = search(db, visible, args)
            elif args.command == "history":
                result = history(visible, args.id)
            elif args.command == "recent":
                result = sorted(
                    (
                        note for note in visible.values()
                        if note["kind"] == "session"
                        and (not args.wraps_only or note.get("wrap") is True)
                        and (not args.project or note["project"] == args.project)
                    ),
                    key=lambda note: (
                        note["effective"],
                        datetime.fromisoformat(note["wrapped_at"]).timestamp() if note.get("wrap") else 0,
                        note["id"],
                    ),
                    reverse=True,
                )[:3]
            else:
                health = db.execute("PRAGMA quick_check").fetchone()[0]
                if health != "ok":
                    raise ValueError(health)
                result = {"records": len(notes), "conflicts": conflicts(visible)}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Memory: {exc}\n")


if __name__ == "__main__":
    main()
