"""Serve the Pipeline Folio and its Markdown plans on loopback."""

import argparse
import hashlib
import json
import re
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from folio import append_entry, build_view, open_items, read_entries, write_atomic

HERE = Path(__file__).resolve().parent
TICKET = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*-T[0-9]+")
SESSION = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
FIELDS = {"title": 180, "project": 100, "phase": 60, "next": 400}
SESSION_FIELDS = {"title": 180, "date": 10}
MAX_BODY = 256_000
MAX_NOTE = 1000
PHASE_ACTIONS = {
    "approve": ("Planned", "Approved", "Plan approved."),
    "reopen": ("Approved", "Planned", "Approval withdrawn."),
    "accept": ("Review", "Done", "Work accepted."),
}
LOCK = threading.Lock()
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/components.css": ("components.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/pipeline.js": ("pipeline.js", "text/javascript"),
    "/components.js": ("components.js", "text/javascript"),
    "/vendor/figtree.woff2": ("node_modules/@fontsource-variable/figtree/files/figtree-latin-wght-normal.woff2", "font/woff2"),
    "/vendor/marked.js": ("node_modules/marked/lib/marked.umd.js", "text/javascript"),
    "/vendor/purify.js": ("node_modules/dompurify/dist/purify.min.js", "text/javascript"),
    "/vendor/mermaid.js": ("node_modules/mermaid/dist/mermaid.min.js", "text/javascript"),
}


def validate_fields(values, limits):
    fields = {}
    for key, limit in limits.items():
        value = values.get(key)
        if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
            raise ValueError(f"{key.capitalize()} must be 1 to {limit} characters.")
        fields[key] = value.strip()
    return fields


def load_document(path, limits):
    raw = path.read_bytes()
    source = raw.decode().replace("\r\n", "\n")
    header, boundary, body = source.removeprefix("---\n").partition("\n---\n")
    if not source.startswith("---\n") or not boundary:
        raise ValueError(f"Invalid frontmatter in {path.name}.")
    metadata = {}
    for line in header.splitlines():
        key, _, value = line.partition(":")
        metadata[key] = json.loads(value)
    return {
        "id": path.stem,
        **validate_fields(metadata, limits),
        "body": body.removeprefix("\n"),
        "revision": hashlib.sha256(raw).hexdigest(),
    }


def load_plan(path):
    plan = load_document(path, FIELDS)
    directory = path.with_suffix('.grilling')
    sessions = [load_document(item, SESSION_FIELDS) for item in directory.glob('*.md') if SESSION.fullmatch(item.stem)]
    plan['sessions'] = sorted(sessions, key=lambda item: (item['date'], item['id']), reverse=True)
    plan.update(load_channel(path.parent.parent / 'channel' / path.name))
    return plan


def load_channel(path):
    if not path.is_file():
        return {'channel': [], 'channelRevision': ''}
    entries = read_entries(path)
    still_open = {entry['id'] for entry in open_items(entries)}
    closed_by = {}
    for entry in entries:
        if entry['re']:
            closed_by.setdefault(entry['re'], entry['id'])
    channel = [
        {key: entry[key] for key in ('id', 'at', 'who', 'to', 'kind', 'text', 're')}
        | {'open': entry['id'] in still_open, 'closedBy': closed_by.get(entry['id'])}
        for entry in reversed(entries)
    ]
    return {'channel': channel, 'channelRevision': hashlib.sha256(path.read_bytes()).hexdigest()}


def save_document(path, values, limits):
    fields = validate_fields(values, limits)
    if limits == SESSION_FIELDS and date.fromisoformat(fields['date']).isoformat() != fields['date']:
        raise ValueError('Enter a session date in YYYY-MM-DD format.')
    body = values.get("body")
    if not isinstance(body, str):
        raise ValueError("Plan body must be Markdown text.")
    header = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
    source = f"---\n{header}\n---\n\n{body.rstrip()}\n"
    if len(source.encode()) > MAX_BODY:
        raise ValueError("Plan is too large.")
    write_atomic(path, source)


def run_action(plan_path, values):
    """Record one of Selwyn's decisions or messages, and move the plan's phase when it calls for it."""
    ticket = plan_path.stem
    action, note = values.get("action"), values.get("text", "")
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        raise ValueError(f"Keep the message under {MAX_NOTE} characters.")
    note = note.strip()
    if action in PHASE_ACTIONS:
        before, after, text = PHASE_ACTIONS[action]
        plan = load_document(plan_path, FIELDS)
        if plan["phase"] != before or plan["revision"] != values.get("revision"):
            return False
        save_document(plan_path, {**plan, "phase": after}, FIELDS)
        append_entry(ticket, "Selwyn", "decision", f"{text} {note}")
    elif action == "grill":
        append_entry(ticket, "Selwyn", "handoff", f"Run a grilling session on this plan. {note}", to="Claude")
    elif action in {"changes", "post"}:
        if not note:
            raise ValueError("Write a message first.")
        reply = values.get("re")
        if reply is not None and type(reply) is not int:
            raise ValueError("Invalid reply.")
        if action == "changes":
            append_entry(ticket, "Selwyn", "handoff", f"Change requested: {note}", to="Claude")
        else:
            append_entry(ticket, "Selwyn", "note" if reply is None else "answer", note, re_id=reply)
    else:
        raise ValueError("Unknown action.")
    return True


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, mime="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        content_type = mime if mime.startswith(("image/", "font/")) else f"{mime}; charset=utf-8"
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, message):
        self.send(status, {"error": message})

    def valid_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.valid_host():
            return self.error(403, "Use the local Folio address.")
        route = urlsplit(self.path).path
        if route == "/api/plans":
            try:
                with LOCK:
                    plans = [load_plan(path) for path in sorted(self.server.plans.glob("*.md")) if TICKET.fullmatch(path.stem)]
            except (ValueError, OSError) as exc:
                return self.error(500, f"Could not read plans. {exc}")
            return self.send(200, plans)
        if route == "/api/build":
            try:
                return self.send(200, build_view(self.server.plans))
            except (ValueError, OSError) as exc:
                return self.error(500, f"Could not read the build board. {exc}")
        if route in ASSETS:
            filename, mime = ASSETS[route]
            try:
                return self.send(200, (HERE / filename).read_bytes(), mime)
            except FileNotFoundError:
                return self.error(503, "Run npm ci in the folio folder.")
        return self.error(404, "Page not found.")

    def valid_origin(self):
        return self.valid_host() and self.headers.get("Origin") in (None, f"http://127.0.0.1:{self.server.server_port}")

    def do_POST(self):
        if not self.valid_origin():
            return self.error(403, "Use the local Folio address.")
        match = re.fullmatch(rf"/api/plans/({TICKET.pattern})/actions", urlsplit(self.path).path)
        if not match:
            return self.error(404, "Page not found.")
        if self.headers.get_content_type() != "application/json":
            return self.error(415, "Expected a JSON action.")
        plan_path = self.server.plans / f"{match[1]}.md"
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                return self.error(413, "Message is empty or too large.")
            values = json.loads(self.rfile.read(length))
            if not isinstance(values, dict):
                return self.error(400, "Expected a JSON action.")
            with LOCK:
                if not plan_path.is_file():
                    return self.error(404, "That ticket has no plan.")
                if not run_action(plan_path, values):
                    return self.error(409, "This plan changed since you opened it. Read the latest version, then decide.")
                return self.send(200, load_plan(plan_path))
        except (ValueError, TypeError) as exc:
            return self.error(400, str(exc))
        except OSError:
            return self.error(500, "Could not save to disk.")

    def do_PUT(self):
        if not self.valid_origin():
            return self.error(403, "Use the local Folio address.")
        route = urlsplit(self.path).path
        path_parts = route.removeprefix("/api/plans/").split("/")
        ticket = path_parts[0]
        if not route.startswith("/api/plans/") or not TICKET.fullmatch(ticket) or len(ticket) > 32:
            return self.error(400, "Enter a ticket ID such as PIPE-T1.")
        is_session = len(path_parts) == 3 and path_parts[1] == 'grilling'
        if is_session and (not SESSION.fullmatch(path_parts[2]) or len(path_parts[2]) > 80):
            return self.error(400, 'Invalid grilling session ID.')
        if len(path_parts) != 1 and not is_session:
            return self.error(404, 'Page not found.')
        if self.headers.get_content_type() != "application/json":
            return self.error(415, "Expected a JSON plan.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                return self.error(413, "Plan is empty or too large.")
            values = json.loads(self.rfile.read(length))
            if not isinstance(values, dict) or "revision" not in values:
                return self.error(400, "Expected a plan and its revision.")
            plan_path = self.server.plans / f"{ticket}.md"
            with LOCK:
                if is_session and not plan_path.is_file():
                    return self.error(404, 'Create the ticket plan before adding a session.')
                path = plan_path.with_suffix('.grilling') / f'{path_parts[2]}.md' if is_session else plan_path
                limits = SESSION_FIELDS if is_session else FIELDS
                current = load_document(path, limits) if path.exists() else None
                if values["revision"] != (current["revision"] if current else None):
                    return self.error(409, "This plan or session changed on disk. Copy your draft, then reload the latest version.")
                path.parent.mkdir(exist_ok=True)
                save_document(path, values, limits)
                updated = load_plan(plan_path)
            return self.send(200 if current else 201, updated)
        except (ValueError, TypeError) as exc:
            return self.error(400, str(exc))
        except OSError:
            return self.error(500, "Could not save the plan to disk.")

    def log_message(self, *_):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8772)
    parser.add_argument("--plans", type=Path, default=HERE / "plans")
    args = parser.parse_args()
    args.plans.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.plans = args.plans.resolve()
        print(f"Pipeline Folio · http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
