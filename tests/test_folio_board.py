import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "folio"))

import folio
import server
from pipeline_shared import config

TITLES = {
    "DEMO-T1": "First",
    "DEMO-T2": "Second ticket",
    "DEMO-T3": "A title that is far too long to fit on one line of the board",
    "DEMO-T4": "Fourth",
}


@pytest.fixture
def build_file(tmp_path, monkeypatch):
    plans = tmp_path / "plans"
    plans.mkdir()
    for ticket, title in TITLES.items():
        (plans / f"{ticket}.md").write_text(
            f'---\ntitle: "{title}"\nproject: "Demo"\nphase: "Building"\nnext: "Build it."\n---\n\nBody\n', encoding="utf-8"
        )
    monkeypatch.setattr(folio, "PLANS", plans)
    monkeypatch.setattr(folio, "CHANNEL", tmp_path / "channel")
    return tmp_path / "build.json"


@pytest.fixture
def run(build_file, monkeypatch, capsys):
    def command(*args):
        monkeypatch.setattr(sys, "argv", ["folio.py", *args])
        folio.main()
        return capsys.readouterr().out

    return command


@pytest.fixture
def get(build_file):
    class QuietServer(ThreadingHTTPServer):
        plans = folio.PLANS

    with QuietServer(("127.0.0.1", 0), server.Handler) as running:
        threading.Thread(target=running.serve_forever, daemon=True).start()

        def fetch(path, host=None):
            address = f"127.0.0.1:{running.server_port}"
            request = urllib.request.Request(f"http://{address}{path}", headers={"Host": host or address})
            try:
                with urllib.request.urlopen(request) as response:
                    body = response.read().decode()
                    return response.status, json.loads(body) if response.headers.get_content_type() == "application/json" else body
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)

        yield fetch
        running.shutdown()


def lane_line(text, number):
    return next(line for line in text.splitlines() if line.startswith(f"  Lane {number}"))


def test_printed_board_lines_up_and_shortens_titles(run):
    run("lane", "DEMO-T4", "--lane", "9", "--step", "merged", "--pr", "7")
    run("lane", "DEMO-T1", "--lane", "1", "--step", "cleanup", "--note", "37 tests pass")
    run("queue", "DEMO-T2", "--after", "DEMO-T1")
    run("lane", "DEMO-T3", "--lane", "2", "--step", "review")
    assert run("board") == (
        "BUILDING NOW\n"
        "                                                    Build  Clean PR    Review Merged\n"
        "  Lane 1  T1 First                                  ■──────▶─────□─────□──────□     37 tests pass\n"
        "  Lane 2  T3 A title that is far too long to fit…   ■──────■─────■─────▶──────□\n"
        "  Reviewer: T3 A title that is far too long to fit…\n"
        "\n"
        "NEXT IN LINE\n"
        "  □ T2 Second ticket                          after DEMO-T1\n"
        "\n"
        "ALREADY IN\n"
        "  ■ T4 Fourth                                 pull request 7\n"
        "\n"
        "1 of 4 tickets merged\n"
    )


def test_each_step_change_reaches_the_api_and_the_printed_board(run, get):
    for index, step in enumerate(["build", "cleanup", "pr", "review"]):
        printed = run("lane", "DEMO-T1", "--lane", "1", "--step", step)
        status, view = get("/api/build")
        assert status == 200
        assert [item["state"] for item in view["lanes"][0]["steps"]] == ["done"] * index + ["now"] + ["todo"] * (4 - index)
        assert printed == run("board")
        assert lane_line(printed, 1).count("■") == index


def test_reviewer_waits_until_a_ticket_is_in_review(run):
    assert "Reviewer: waiting" in run("lane", "DEMO-T1", "--lane", "1", "--step", "pr")
    assert "Reviewer: T1 First" in run("lane", "DEMO-T1", "--lane", "1", "--step", "review")


def test_back_returns_the_ticket_to_build_and_shows_the_round(run, get):
    run("lane", "DEMO-T1", "--lane", "1", "--step", "review")
    line = lane_line(run("lane", "DEMO-T1", "--lane", "1", "--back", "1", "--note", "2 findings"), 1)
    assert "▶──────□─────□─────□──────□     Sent back, round 1: 2 findings" in line
    assert get("/api/build")[1]["lanes"][0]["note"] == "Sent back, round 1: 2 findings"
    assert "Sent back, round 1: fixed one" in run("lane", "DEMO-T1", "--lane", "1", "--step", "build", "--note", "fixed one")
    assert "Sent back" not in run("lane", "DEMO-T1", "--lane", "1", "--step", "cleanup")


def test_starting_a_lane_takes_the_ticket_out_of_the_queue(run, get):
    run("queue", "DEMO-T1", "--after", "DEMO-T2")
    run("queue", "DEMO-T1", "--after", "DEMO-T3")
    assert [item["note"] for item in get("/api/build")[1]["queue"]] == ["DEMO-T3"]
    run("lane", "DEMO-T1", "--lane", "1", "--step", "build")
    view = get("/api/build")[1]
    assert view["queue"] == [] and view["total"] == 1


def test_queue_takes_a_ticket_out_of_its_lane(run, get):
    run("lane", "DEMO-T1", "--lane", "1", "--step", "review", "--note", "Checking")
    run("queue", "DEMO-T1", "--after", "a decision")
    view = get("/api/build")[1]
    assert view["lanes"] == []
    assert [(item["ticket"], item["note"]) for item in view["queue"]] == [("DEMO-T1", "a decision")]
    run("lane", "DEMO-T2", "--lane", "1", "--step", "build")
    run("lane", "DEMO-T1", "--lane", "2", "--step", "build")


def test_merged_frees_the_lane_and_keeps_the_pull_request(run, get):
    run("lane", "DEMO-T1", "--lane", "1", "--step", "pr", "--pr", "5")
    run("lane", "DEMO-T1", "--lane", "1", "--step", "merged")
    view = get("/api/build")[1]
    assert view["lanes"] == []
    assert [(item["ticket"], item["pr"]) for item in view["merged"]] == [("DEMO-T1", 5)]
    run("lane", "DEMO-T2", "--lane", "1", "--step", "build")


@pytest.mark.parametrize("args, message", [
    (["lane", "DEMO-T99", "--lane", "2", "--step", "build"], "DEMO-T99 has no plan"),
    (["queue", "DEMO-T99", "--after", "DEMO-T1"], "DEMO-T99 has no plan"),
    (["lane", "../x", "--lane", "2", "--step", "build"], "not a ticket ID"),
    (["lane", "DEMO-T2", "--lane", "0", "--step", "build"], "from 1 up"),
    (["lane", "DEMO-T2", "--lane", "-1", "--step", "build"], "from 1 up"),
    (["lane", "DEMO-T2", "--lane", "2", "--step", "shipping"], "invalid choice"),
    (["lane", "DEMO-T2", "--lane", "1", "--step", "build"], "Lane 1 is already working on DEMO-T1"),
    (["lane", "DEMO-T1", "--lane", "2", "--step", "build"], "DEMO-T1 is already in lane 1"),
    (["lane", "DEMO-T1", "--lane", "1", "--back", "0"], "from 1 up"),
    (["lane", "DEMO-T1", "--lane", "1", "--back", "1", "--step", "review"], "Leave out --step"),
    (["lane", "DEMO-T1", "--lane", "1"], "Give a --step"),
    (["lane", "DEMO-T1", "--lane", "1", "--step", "merged"], "Give the pull request number"),
    (["queue", "DEMO-T4", "--after", "DEMO-T2"], "DEMO-T4 is already merged"),
    (["queue", "DEMO-T2", "--after", " "], "what the ticket waits for"),
])
def test_refused_commands_explain_and_change_nothing(run, build_file, capsys, args, message):
    run("lane", "DEMO-T4", "--lane", "1", "--step", "merged", "--pr", "7")
    run("lane", "DEMO-T1", "--lane", "1", "--step", "build")
    before = build_file.read_bytes()
    with pytest.raises(SystemExit) as stopped:
        run(*args)
    assert stopped.value.code not in (0, None)
    assert message in f"{stopped.value.code}{capsys.readouterr().err}"
    assert build_file.read_bytes() == before


def test_empty_board_says_nothing_is_being_built(run, get, build_file):
    assert "Nothing is being built." in run("board")
    assert not build_file.exists()
    assert get("/api/build") == (200, {"lanes": [], "reviewing": [], "queue": [], "merged": [], "total": 0})


@pytest.mark.parametrize("damaged", [
    b"", b"{", b"[]", b"\xff", b'{"DEMO-T1": {}}', b'{"DEMO-T1": null}',
    b'{"DEMO-T1": {"step": "nope", "lane": 1, "note": "", "back": 0, "pr": 0}}',
    b'{"<b>": {"step": "build", "lane": 1, "note": "", "back": 0, "pr": 0}}',
])
def test_damaged_file_is_reported_without_breaking_tickets(run, get, build_file, damaged):
    build_file.write_bytes(damaged)
    for args in (["board"], ["lane", "DEMO-T1", "--lane", "1", "--step", "build"]):
        with pytest.raises(SystemExit, match="build.json is damaged"):
            run(*args)
    assert build_file.read_bytes() == damaged
    status, body = get("/api/build")
    assert status == 500 and "build.json is damaged" in body["error"]
    status, plans = get("/api/plans")
    assert status == 200 and len(plans) == len(TITLES)


def test_board_api_refuses_another_host(get):
    assert get("/api/build", host="example.com")[0] == 403


def test_notes_reach_the_page_unchanged(run, get):
    note = "<img src=x onerror=alert(1)>"
    run("lane", "DEMO-T1", "--lane", "1", "--step", "build", "--note", note)
    assert get("/api/build")[1]["lanes"][0]["note"] == note


def test_pipeline_script_is_served(get):
    assert '<script defer src="/pipeline.js"></script>' in get("/")[1]
    status, script = get("/pipeline.js")
    assert status == 200 and "pipeline-map" in script


def test_pipeline_page_shows_the_configured_verdict_limits(get):
    limits = config.load("costs")["verdict"]
    rows = {
        "min_margin": ("Profit as a share of the price", 100, "%"),
        "min_roi": ("Profit as a share of the cost", 100, "%"),
        "min_monthly_sales": ("Sales in a month", 1, ""),
        "min_price_stability": ("Price now against the 90-day average", 100, "%"),
    }
    assert limits["buy"].keys() | limits["watch"].keys() == rows.keys()
    page = get("/")[1]
    for key, (label, scale, unit) in rows.items():
        buy, watch = (f"{limits[verdict][key] * scale:g}{unit} or more" if key in limits[verdict] else "Any" for verdict in ("buy", "watch"))
        assert f"<tr><th>{label}</th><td>{buy}</td><td>{watch}</td></tr>" in page
