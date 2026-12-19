import os
import signal
import socket
import subprocess
import sys
import time

import pytest

import run_dashboard
from test_missing_feeds import ROOT

SERVER = """
import socket, subprocess, sys, time
if sys.argv[1] == "parent":
    subprocess.Popen([sys.executable, "-c", sys.argv[3], "child", sys.argv[2], ""])
    time.sleep(60)
server = socket.create_server(("localhost", int(sys.argv[2])))
while True:
    server.accept()[0].close()
"""


def free_port():
    with socket.create_server(("localhost", 0)) as server:
        return server.getsockname()[1]


def start(ports, commands=None):
    servers = {port: ([sys.executable, "-c", SERVER, "parent", str(port), SERVER], ".") for port in ports}
    code = (f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r})\nimport run_dashboard as d\n"
            f"d.VITE, d.SERVERS = d.__file__, {commands or servers!r}\nd.main()")
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_one_signal_stops_both_servers_and_what_they_started(sent):
    ports = [free_port(), free_port()]
    running = start(ports)
    while "is ready" not in (line := running.stdout.readline()):
        assert line
    os.kill(running.pid, sent)
    output, _ = running.communicate(timeout=20)
    assert running.returncode == 0
    assert "The dashboard has stopped" in output
    deadline = time.time() + 5
    while any(map(run_dashboard.in_use, ports)) and time.time() < deadline:
        time.sleep(0.1)
    assert not any(map(run_dashboard.in_use, ports))


def test_if_one_server_stops_the_other_is_stopped_too():
    port, broken = free_port(), free_port()
    running = start([], {port: ([sys.executable, "-c", SERVER, "child", str(port), ""], "."),
                         broken: ([sys.executable, "-c", "raise SystemExit(1)"], ".")})
    output, _ = running.communicate(timeout=20)
    assert running.returncode == 1
    assert "one of the dashboard's servers stopped" in output
    assert not run_dashboard.in_use(port)


def test_a_port_that_is_taken_is_named_and_nothing_starts(monkeypatch):
    with socket.create_server(("localhost", 0)) as server:
        taken, unused = server.getsockname()[1], free_port()
        monkeypatch.setattr(run_dashboard, "VITE", run_dashboard.__file__)
        monkeypatch.setattr(run_dashboard, "SERVERS", {taken: None, unused: None})
        with pytest.raises(SystemExit) as error:
            run_dashboard.main()
    assert f"port {taken} is already in use" in str(error.value)
    assert str(unused) not in str(error.value)


def test_a_dashboard_that_is_not_installed_says_so(monkeypatch):
    monkeypatch.setattr(run_dashboard, "VITE", "/missing")
    with pytest.raises(SystemExit, match="make setup"):
        run_dashboard.main()
