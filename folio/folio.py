#!/usr/bin/env python3
"""Agent channel and build board for Pipeline Folio.

Usage:
  folio.py entry TICKET WHO KIND TEXT [--to WHO] [--re N]
  folio.py show TICKET [--last N]
  folio.py open [TICKET]
  folio.py hook claude|codex      (reads the hook event JSON on stdin)
  folio.py lane TICKET --lane N --step build|cleanup|pr|review|merged [--note TEXT] [--pr N]
  folio.py lane TICKET --lane N --back ROUND [--note TEXT]
  folio.py queue TICKET --after TEXT
  folio.py board
"""

import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

FOLIO = Path(__file__).resolve().parent
CHANNEL = FOLIO / "channel"
PLANS = FOLIO / "plans"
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
PLAN_TITLE = re.compile(r'^title: *(".*") *$', re.MULTILINE)
STEPS = {"build": "Build", "cleanup": "Clean up", "pr": "Pull request", "review": "Review", "merged": "Merged"}
NOT_STARTED = {"step": "queued", "lane": 0, "note": "", "back": 0, "pr": 0}
TITLE_WIDTH = 36


def ticket_arg(value):
    if not TICKET.fullmatch(value):
        raise argparse.ArgumentTypeError(f"not a ticket ID: {value}")
    return value


def positive(value):
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError(f"must be a whole number from 1 up, not {value}")
    return int(value)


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


def write_atomic(path, source):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.stem}.", delete=False) as temp:
        temporary_path = Path(temp.name)
        try:
            temp.write(source)
            temp.flush()
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)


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
    number = append_entry(args.ticket, args.who, args.kind, args.text, args.to, args.re)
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


def read_build(plans):
    try:
        build = json.loads((plans.parent / "build.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        build = None
    types = {key: type(value) for key, value in NOT_STARTED.items()}
    if not isinstance(build, dict) or not all(
        TICKET.fullmatch(ticket)
        and isinstance(entry, dict)
        and {key: type(value) for key, value in entry.items()} == types
        and entry["step"] in ("queued", *STEPS)
        for ticket, entry in build.items()
    ):
        raise ValueError("folio/build.json is damaged. Fix it, or delete it to start an empty board.")
    return build


@contextmanager
def editing_build(ticket):
    if not (PLANS / f"{ticket}.md").is_file():
        raise ValueError(f"{ticket} has no plan in Folio.")
    path = PLANS.parent / "build.json"
    with locked(path):
        build = read_build(PLANS)
        yield build
        write_atomic(path, json.dumps(build, ensure_ascii=False, indent=2) + "\n")


def set_lane(args):
    if args.back and args.step not in (None, "build"):
        raise ValueError("--back returns the ticket to the build step. Leave out --step.")
    if not args.back and not args.step:
        raise ValueError("Give a --step, or --back with the round.")
    step = args.step or "build"
    with editing_build(args.ticket) as build:
        for ticket, entry in build.items():
            if ticket != args.ticket and entry["lane"] == args.lane:
                raise ValueError(f"Lane {args.lane} is already working on {ticket}.")
        old = build.pop(args.ticket, NOT_STARTED)
        if old["lane"] not in (0, args.lane):
            raise ValueError(f"{args.ticket} is already in lane {old['lane']}.")
        kept = old if old["step"] == step else NOT_STARTED
        pr = args.pr or (old["pr"] if old["lane"] else 0)
        if step == "merged" and not pr:
            raise ValueError("Give the pull request number with --pr.")
        build[args.ticket] = {
            "step": step,
            "lane": 0 if step == "merged" else args.lane,
            "note": kept["note"] if args.note is None else " ".join(args.note.split()),
            "back": args.back or kept["back"],
            "pr": pr,
        }
    print_board(args)


def set_queue(args):
    after = " ".join(args.after.split())
    if not after:
        raise ValueError("Say what the ticket waits for with --after.")
    with editing_build(args.ticket) as build:
        old = build.get(args.ticket, NOT_STARTED)
        if old["step"] != "queued":
            raise ValueError(f"{args.ticket} is already {'merged' if old['step'] == 'merged' else 'in lane ' + str(old['lane'])}.")
        build[args.ticket] = {**NOT_STARTED, "note": after}
    print_board(args)


def plan_title(plans, ticket):
    try:
        return json.loads(PLAN_TITLE.search((plans / f"{ticket}.md").read_text(encoding="utf-8"))[1])
    except (OSError, ValueError, TypeError):
        return ticket


def build_view(plans):
    """Describe the board once, for both the page and the printed version."""
    tickets = [{"ticket": ticket, "title": plan_title(plans, ticket), **entry} for ticket, entry in read_build(plans).items()]
    lanes = sorted((item for item in tickets if item["lane"]), key=lambda item: item["lane"])
    for item in lanes:
        current = list(STEPS).index(item["step"])
        item["steps"] = [
            {"name": name, "state": "done" if index < current else "now" if index == current else "todo"}
            for index, name in enumerate(STEPS.values())
        ]
        if item["back"]:
            item["note"] = f"Sent back, round {item['back']}" + (f": {item['note']}" if item["note"] else "")
    return {
        "lanes": lanes,
        "reviewing": [item for item in lanes if item["step"] == "review"],
        "queue": [item for item in tickets if item["step"] == "queued"],
        "merged": [item for item in tickets if item["step"] == "merged"],
        "total": len(tickets),
    }


def board_text(view):
    def name(item):
        title = item["title"]
        if len(title) > TITLE_WIDTH:
            title = title[:TITLE_WIDTH - 1].rstrip() + "…"
        return f"{item['ticket'].rpartition('-')[2]} {title}"

    marks = {"done": "■", "now": "▶", "todo": "□"}
    width = max((len(name(item)) for key in ("lanes", "queue", "merged") for item in view[key]), default=0)
    label = max((len(f"Lane {item['lane']}") for item in view["lanes"]), default=0)
    lines = ["BUILDING NOW"]
    if view["lanes"]:
        lines.append(f"  {'':{label}}  {'':{width}}   Build  Clean PR    Review Merged")
        for item in view["lanes"]:
            track = "{}──────{}─────{}─────{}──────{}".format(*(marks[step["state"]] for step in item["steps"]))
            lines.append(f"  {'Lane ' + str(item['lane']):{label}}  {name(item):{width}}   {track}     {item['note']}".rstrip())
    else:
        lines.append("  Nothing is being built.")
    lines.append(f"  Reviewer: {', '.join(map(name, view['reviewing'])) or 'waiting for a pull request'}")
    lines += ["", "NEXT IN LINE"]
    lines += [f"  □ {name(item):{width}}   after {item['note']}" for item in view["queue"]] or ["  No tickets waiting."]
    lines += ["", "ALREADY IN"]
    lines += [f"  ■ {name(item):{width}}   pull request {item['pr']}" for item in view["merged"]] or ["  Nothing merged yet."]
    lines += ["", f"{len(view['merged'])} of {view['total']} tickets merged"]
    return "\n".join(lines)


def print_board(args):
    print(board_text(build_view(PLANS)))


def main():
    parser = argparse.ArgumentParser(description="Pipeline Folio agent channel and build board")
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

    lane_cmd = commands.add_parser("lane", help="record a ticket's build step")
    lane_cmd.add_argument("ticket", type=ticket_arg)
    lane_cmd.add_argument("--lane", type=positive, required=True)
    lane_cmd.add_argument("--step", choices=STEPS)
    lane_cmd.add_argument("--note")
    lane_cmd.add_argument("--back", type=positive, metavar="ROUND", help="return the ticket to the build step after a failed review")
    lane_cmd.add_argument("--pr", type=positive, help="pull request number")
    lane_cmd.set_defaults(run=set_lane)

    queue_cmd = commands.add_parser("queue", help="add or update a waiting ticket")
    queue_cmd.add_argument("ticket", type=ticket_arg)
    queue_cmd.add_argument("--after", required=True, help="what the ticket waits for")
    queue_cmd.set_defaults(run=set_queue)

    board_cmd = commands.add_parser("board", help="print the build board")
    board_cmd.set_defaults(run=print_board)

    args = parser.parse_args()
    try:
        args.run(args)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
