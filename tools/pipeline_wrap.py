#!/usr/bin/env python3
"""Prepare and commit an explicitly approved, QA-reviewed pipeline wrap."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from pipeline_memory import ROOT, read_sources, validate


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".wrap-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def build_records(items):
    if not isinstance(items, list) or not items:
        raise ValueError("records must be a nonempty list")
    result = {}
    for item in items:
        path, content = item["path"], item["content"]
        if not isinstance(path, str) or not re.fullmatch(
            r"(Projects|Decisions|Sessions)/[a-z0-9][a-z0-9-]*\.md", path
        ):
            raise ValueError(f"invalid note path: {path!r}")
        if path in result or not isinstance(content, str) or not content.strip():
            raise ValueError(f"duplicate path or empty content: {path}")
        result[path] = content.encode("utf-8")
    return result


def validate_update(vault, current, changes):
    for path in changes:
        target = vault / path
        if target.is_symlink() or not target.parent.is_dir() or target.parent.resolve() != target.parent:
            raise ValueError(f"invalid target: {path}")
    records = validate({**current, **changes})
    wraps = [
        note for note in records.values()
        if note["path"] in changes and note["kind"] == "session" and note.get("wrap") is True
    ]
    if len(wraps) != 1:
        raise ValueError("each batch must include exactly one session note with wrap: true")
    return wraps[0]["path"]


def prepare(draft, current, vault):
    changes = build_records(draft["records"])
    wrap = validate_update(vault, current, changes)
    records = [
        {"path": path, "content": data.decode("utf-8"), "sha256": sha256(data),
         "base_sha256": sha256(current[path]) if path in current else None}
        for path, data in sorted(changes.items())
    ]
    manifest = {"records": records, "wrap": wrap}
    return {**manifest, "digest": sha256(canonical(manifest))}


def verify_review(batch, review, changes):
    manifest = {key: batch[key] for key in ("records", "wrap")}
    digest = sha256(canonical(manifest))
    if batch.get("digest") != digest or review.get("digest") != digest:
        raise ValueError("QA digest does not match the prepared batch")
    expected = {
        (path, sha256(data), "PASS") for path, data in changes.items()
    }
    entries = review.get("records", [])
    received = {(item["path"], item["sha256"], item["verdict"]) for item in entries}
    if review.get("verdict") != "PASS" or len(entries) != len(expected) or received != expected:
        raise ValueError("every exact record and destination needs a QA PASS")
    for item in batch["records"]:
        if item["sha256"] != sha256(changes[item["path"]]):
            raise ValueError("prepared record hash does not match its content")
    return digest


def apply(vault, marker, current, batch, review):
    changes = build_records(batch["records"])
    digest = verify_review(batch, review, changes)
    pending = read_json(marker) if marker.exists() else None
    if pending and pending["digest"] != digest:
        raise ValueError("a different wrap is pending; resume that reviewed batch first")

    for item in batch["records"]:
        path = item["path"]
        current_hash = sha256(current[path]) if path in current else None
        if current_hash not in {item["base_sha256"], item["sha256"]}:
            raise ValueError(f"{path} changed after staging; prepare and review it again")

    wrap = validate_update(vault, current, changes)
    if batch["wrap"] != wrap:
        raise ValueError("the prepared handoff path does not match the reviewed session note")

    writes = {path: data for path, data in changes.items() if current.get(path) != data}
    if writes:
        write_atomic(marker, canonical({"digest": digest, "wrap": wrap}))
        written = []
        try:
            for path, data in writes.items():
                write_atomic(vault / path, data)
                written.append(path)
        except OSError:
            for path in reversed(written):
                if path in current:
                    write_atomic(vault / path, current[path])
                else:
                    (vault / path).unlink()
            if pending is None:
                marker.unlink()
            raise
    marker.unlink(missing_ok=True)
    return {"wrap": wrap, "written": sorted(writes), "digest": digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=ROOT / "context")
    subcommands = parser.add_subparsers(dest="action", required=True)
    draft = subcommands.add_parser("prepare")
    draft.add_argument("draft", type=Path)
    commit = subcommands.add_parser("apply")
    commit.add_argument("batch", type=Path)
    commit.add_argument("review", type=Path)
    commit.add_argument("--approved", action="store_true", required=True,
                        help="assert the user approved the exact reviewed batch")
    args = parser.parse_args()
    try:
        vault = args.vault.resolve(strict=True)
        cache = vault / ".cache"
        cache.mkdir(exist_ok=True)
        marker = cache / "wrap-pending.json"
        with (cache / "refresh.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = read_sources(vault)
            if args.action == "prepare":
                if marker.exists():
                    raise ValueError("a wrap is pending; resume its prepared and reviewed batch first")
                result = prepare(read_json(args.draft), current, vault)
            else:
                result = apply(vault, marker, current, read_json(args.batch), read_json(args.review))
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (AttributeError, OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"Wrap: {exc}\n")


if __name__ == "__main__":
    main()
