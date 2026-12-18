#!/usr/bin/env python3
"""Agent channel for Pipeline Folio: Claude, Codex and Selwyn post per-ticket entries.

Usage:
  folio.py entry TICKET WHO KIND TEXT [--to WHO] [--re N]
  folio.py show TICKET [--last N]
  folio.py open [TICKET]
  folio.py hook claude|codex      (reads the hook event JSON on stdin)
"""

import argparse
import fcntl
import json
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

FOLIO = Path(__file__).resolve().parent
CHANNEL = FOLIO / "channel"
SEEN = CHANNEL / ".seen.json"
TICKET = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*-T[0-9]+")
WHO = ("Claude", "Codex", "Selwyn")
KINDS = ("finding", "evidence", "decision", "question", "answer", "handoff", "done", "note")
NEEDS_REPLY = {"handoff", "question"}
ENTRY = re.compile(
    r"^- \*\*#(?P<id>\d+)\*\* · (?P<at>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) · (?P<who>\w+)"
    r"(?: → (?P<to>\w+))? · (?P<kind>\w+) · (?P<text>.*)$"
)
REPLY = re.compile(r"^re #(\d+) · ")


def ticket_arg(value):
    if not TICKET.fullmatch(value):
        raise argparse.ArgumentTypeError(f"not a ticket ID: {value}")
    return value


def channel_path(ticket):
    return CHANNEL / f"{ticket}.md"


def read_entries(path):
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = ENTRY.match(line)
        if match:
            entry = match.groupdict()
            entry["id"] = int(entry["id"])
            reply = REPLY.match(entry["text"])
            entry["re"] = int(reply.group(1)) if reply else None
            entry["ticket"] = path.stem
            entries.append(entry)
    return entries


def open_items(entries):
    answered = {entry["re"] for entry in entries if entry["re"]}
    return [e for e in entries if e["kind"] in NEEDS_REPLY and e["id"] not in answered]


def render(entry, with_ticket=False):
    to = f" → {entry['to']}" if entry["to"] else ""
    prefix = f"{entry['ticket']} " if with_ticket else ""
    return f"{prefix}#{entry['id']} · {entry['at']} · {entry['who']}{to} · {entry['kind']} · {entry['text']}"


@contextmanager
def locked(path):
    CHANNEL.mkdir(exist_ok=True)
    with open(path.with_name(f".{path.stem}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def append_entry(ticket, who, kind, text, to=None, re_id=None):
    text = " ".join(text.split())
    if re_id is not None:
        text = f"re #{re_id} · {text}"
    path = channel_path(ticket)
    with locked(path):
        entries = read_entries(path)
        if re_id is not None and re_id not in {e["id"] for e in entries}:
            raise ValueError(f"{ticket} has no entry #{re_id}")
        if not path.exists():
            path.write_text(
                f"# {ticket} · agent channel\n\n"
                f"Plan: [../plans/{ticket}.md](../plans/{ticket}.md). "
                "Append with `folio/folio.py entry`; see [README](README.md).\n\n",
                encoding="utf-8",
            )
        number = max((e["id"] for e in entries), default=0) + 1
        target = f" → {to}" if to else ""
        at = datetime.now().strftime("%Y-%m-%d %H:%M")
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"- **#{number}** · {at} · {who}{target} · {kind} · {text}\n")
    return number


def add_entry(args):
    try:
        number = append_entry(args.ticket, args.who, args.kind, args.text, args.to, args.re)
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"{args.ticket} #{number} added")


def show(args):
    for entry in read_entries(channel_path(args.ticket))[-args.last:]:
        print(render(entry))


def all_entries():
    return {path.stem: read_entries(path) for path in sorted(CHANNEL.glob("*.md")) if TICKET.fullmatch(path.stem)}


def list_open(args):
    channels = all_entries()
    tickets = [args.ticket] if args.ticket else channels
    for ticket in tickets:
        for entry in open_items(channels.get(ticket, [])):
            print(render(entry, with_ticket=True))


def load_seen():
    try:
        return json.loads(SEEN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def hook_context(agent, event_name):
    me = agent.capitalize()
    channels = all_entries()
    seen = load_seen()
    mine = seen.setdefault(agent, {})
    lines = []

    waiting = [e for entries in channels.values() for e in open_items(entries) if e["to"] in (me, None) and e["who"] != me]
    if event_name == "SessionStart":
        cutoff = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
        lines.append(
            f"Pipeline Folio channel ({me}). Read folio/channel/README.md for the protocol. "
            "Per-ticket pages are folio/channel/<TICKET>.md."
        )
        for ticket, entries in channels.items():
            recent = [e for e in entries if e["at"] >= cutoff][-5:]
            if recent:
                lines.append(f"{ticket}, latest:")
                lines.extend(f"  {render(e)}" for e in recent)
    else:
        new = [
            e for ticket, entries in channels.items() for e in entries
            if e["id"] > mine.get(ticket, 0) and e["who"] != me
        ]
        if new:
            lines.append("New Folio channel entries since your last turn:")
            lines.extend(f"  {render(e, with_ticket=True)}" for e in new)
    if waiting:
        lines.append(f"Open handoffs and questions for {me}:")
        lines.extend(f"  {render(e, with_ticket=True)}" for e in waiting)
    lines.append(
        f"Post findings, decisions, questions and handoffs as {me} with "
        f"`python3 folio/folio.py entry TICKET {me} KIND \"text\"` before replying; "
        "answer or close one with --re N. End the reply with one line `Channel: …` naming what you posted, or `Channel: nothing new`."
    )

    for ticket, entries in channels.items():
        if entries:
            mine[ticket] = entries[-1]["id"]
    try:
        SEEN.write_text(json.dumps(seen, indent=2), encoding="utf-8")
    except OSError:
        pass
    return "\n".join(lines)


def hook(args):
    try:
        event = json.load(sys.stdin)
        event_name = event.get("hook_event_name", "UserPromptSubmit")
    except (OSError, ValueError, AttributeError):
        event_name = "UserPromptSubmit"
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": event_name,
            "additionalContext": hook_context(args.agent, event_name),
        }
    }))


def main():
    parser = argparse.ArgumentParser(description="Pipeline Folio agent channel")
    commands = parser.add_subparsers(dest="command", required=True)

    entry = commands.add_parser("entry", help="append an entry")
    entry.add_argument("ticket", type=ticket_arg)
    entry.add_argument("who", choices=WHO)
    entry.add_argument("kind", choices=KINDS)
    entry.add_argument("text")
    entry.add_argument("--to", choices=WHO)
    entry.add_argument("--re", type=int, help="entry number this answers or closes")
    entry.set_defaults(run=add_entry)

    show_cmd = commands.add_parser("show", help="print a ticket's entries")
    show_cmd.add_argument("ticket", type=ticket_arg)
    show_cmd.add_argument("--last", type=int, default=20)
    show_cmd.set_defaults(run=show)

    open_cmd = commands.add_parser("open", help="list unanswered handoffs and questions")
    open_cmd.add_argument("ticket", type=ticket_arg, nargs="?")
    open_cmd.set_defaults(run=list_open)

    hook_cmd = commands.add_parser("hook", help="emit hook context for an agent")
    hook_cmd.add_argument("agent", choices=("claude", "codex"))
    hook_cmd.set_defaults(run=hook)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
