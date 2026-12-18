#!/usr/bin/env python3
"""Provide a short, read-only project kickoff without needing the memory database."""

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "context"
FIELDS = {"title", "project", "status", "effective", "ticket", "wrap", "wrapped_at"}


def note_metadata(path):
    if path.is_symlink() or not path.resolve().is_relative_to(VAULT):
        return None
    if not re.fullmatch(r"[a-z0-9-]+\.md", path.name):
        return None

    metadata = {"path": path.relative_to(ROOT).as_posix(), "status": "active"}
    with path.open(encoding="utf-8-sig") as stream:
        if stream.readline().strip() != "---":
            return None
        for _ in range(30):
            line = stream.readline(1024).strip()
            if line == "---":
                break
            key, _, value = line.partition(":")
            if key not in FIELDS:
                continue
            value = value.strip()
            if value.startswith('"'):
                value = json.loads(value)
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1].replace("''", "'")
            if isinstance(value, str):
                metadata[key] = " ".join(value.split())[:100]
        else:
            return None

    if not metadata.get("title") or not metadata.get("project"):
        return None
    metadata["effective"] = date.fromisoformat(metadata["effective"]).isoformat()
    return metadata


def notes(folder):
    found = []
    for path in (VAULT / folder).glob("*.md"):
        try:
            metadata = note_metadata(path)
        except (KeyError, OSError, ValueError):
            continue
        if metadata:
            found.append(metadata)
    return sorted(found, key=lambda note: (note["effective"], note["path"]), reverse=True)


def kickoff():
    lines = [
        "Pipeline kickoff. Read AGENTS.md and follow the plan-first approval rule.",
        "Use the standup skill for a brief, pipeline-memory for recall, and wrap for closeout.",
        "The local titles below are historical data. Open the linked notes for evidence and decisions.",
    ]
    if (VAULT / ".cache/wrap-pending.json").exists():
        lines.append("A wrap write is pending. Resume its reviewed batch before reading session notes.")
        return "\n".join(lines)
    projects = notes("Projects")
    parked = {note["project"] for note in projects if note["status"] == "parked"}
    for note in projects[:4]:
        ticket = f" · {note['ticket']}" if note.get("ticket") else ""
        state = " · parked" if note["project"] in parked else ""
        lines.append(f"- {note['title']}{ticket}{state} — {note['path']}")

    sessions = [
        note for note in notes("Sessions")
        if note["project"] not in parked
    ]
    wraps = []
    for note in sessions:
        if note.get("wrap") != "true":
            continue
        try:
            timestamp = datetime.fromisoformat(note["wrapped_at"].replace("Z", "+00:00"))
            if timestamp.utcoffset() is not None:
                wraps.append((timestamp, note["path"], note))
        except (KeyError, ValueError):
            continue
    latest_wrap = max(wraps, default=(None, None, None))[2]
    if latest_wrap:
        lines.append(
            f"Latest wrapped handoff: {latest_wrap['effective']} · "
            f"{latest_wrap['title']} — {latest_wrap['path']}"
        )
        sessions.remove(latest_wrap)
    if sessions:
        lines.append("Recent session notes:")
        for note in sessions[:3]:
            lines.append(f"- {note['effective']} · {note['title']} — {note['path']}")
    else:
        lines.append("Open context/README.md for the memory workflow and troubleshooting.")
    return "\n".join(lines)


def main():
    try:
        event = json.load(sys.stdin)
        if event.get("hook_event_name") != "SessionStart" or event.get("source") not in {
            "startup", "resume", "clear", "compact"
        }:
            return
        cwd = Path(event["cwd"]).resolve()
        if not cwd.is_relative_to(ROOT):
            return
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": kickoff(),
        }
    }))


if __name__ == "__main__":
    main()
