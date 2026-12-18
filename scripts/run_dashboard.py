"""Run the dashboard's API and web server until Ctrl+C, then stop both (make dashboard)."""

import os
import signal
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "dashboard", "web")
VITE = os.path.join(WEB, "node_modules", ".bin", "vite")
API_PORT, WEB_PORT = 8500, 5173
SERVERS = {
    API_PORT: ([sys.executable, "-m", "uvicorn", "dashboard.api.main:app", "--port", str(API_PORT),
                "--reload", "--reload-dir", "dashboard/api", "--reload-dir", "shared"], ROOT),
    WEB_PORT: ([VITE, "--port", str(WEB_PORT), "--strictPort", "--clearScreen", "false"], WEB),
}
START_S, STOP_S = 60, 5


def in_use(port: int) -> bool:
    try:
        socket.create_connection(("localhost", port), timeout=1).close()
    except OSError:
        return False
    return True


def stop(servers: list[subprocess.Popen]) -> None:
    """Stop each server together with the processes it started."""
    for sent, patience in ((signal.SIGTERM, STOP_S), (signal.SIGKILL, STOP_S)):
        for server in servers:
            try:
                os.killpg(server.pid, sent)
            except (ProcessLookupError, PermissionError):
                continue
        for server in servers:
            try:
                server.wait(patience)
            except subprocess.TimeoutExpired:
                continue


def run() -> str:
    """Start both servers and return why they stopped."""
    servers = []
    try:
        for command, folder in SERVERS.values():
            servers.append(subprocess.Popen(command, cwd=folder, start_new_session=True))
        deadline, ready = time.time() + START_S, False
        while all(server.poll() is None for server in servers):
            if not ready and all(map(in_use, SERVERS)):
                ready = True
                print(f"\nThe dashboard is ready: http://localhost:{WEB_PORT}\nPress Ctrl+C to stop it.\n", flush=True)
            if not ready and time.time() > deadline:
                return f"ERROR: the dashboard didn't start in {START_S} seconds."
            time.sleep(0.2)
        return "ERROR: one of the dashboard's servers stopped, so both were stopped. The reason is above."
    except KeyboardInterrupt:
        return ""
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        stop(servers)


def main() -> None:
    if not os.path.exists(VITE):
        sys.exit("ERROR: the dashboard isn't installed. Run `make setup` first.")
    if taken := [port for port in SERVERS if in_use(port)]:
        sys.exit("\n".join(f"ERROR: port {port} is already in use. Find what is using it with "
                           f"`lsof -i :{port}`, stop it, then try again." for port in taken))
    for closing in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(closing, signal.default_int_handler)
    problem = run()
    print("\nThe dashboard has stopped.")
    sys.exit(problem or 0)


if __name__ == "__main__":
    main()
