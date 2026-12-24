"""One-click launcher for Kept.

Starts the local server if it is not already running, opens the default
browser at the app, and keeps running until the window is closed or
Ctrl+C is pressed.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 8765
PORT_RANGE = 10
# System proxy settings can intercept loopback health checks; talk to localhost directly.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_kept(port: int) -> bool:
    """Return True when a healthy Kept instance answers on 127.0.0.1:port."""
    try:
        # /api/health may spend about a second probing the model provider.
        with _LOCAL.open(
            f"http://127.0.0.1:{port}/api/health", timeout=5
        ) as response:
            if response.status != 200:
                return False
            data = json.loads(response.read().decode("utf-8"))
            return data.get("status") == "ok"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def port_free(port: int) -> bool:
    """Return True when 127.0.0.1:port can be bound right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def main() -> int:
    base_port = int(os.environ.get("KEPT_PORT", str(DEFAULT_PORT)))
    candidates = range(base_port, base_port + PORT_RANGE)

    for port in candidates:
        if is_kept(port):
            url = f"http://127.0.0.1:{port}/"
            print(f"Kept is already running. Opening {url}")
            webbrowser.open(url)
            return 0

    chosen = next((port for port in candidates if port_free(port)), None)
    if chosen is None:
        print("No free local port was found for Kept.", file=sys.stderr)
        return 1

    env = os.environ.copy()
    env["KEPT_PORT"] = str(chosen)
    url = f"http://127.0.0.1:{chosen}/"
    print(f"Starting Kept on {url} ...")
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "run.py")],
        cwd=str(ROOT),
        env=env,
    )
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            if process.poll() is not None:
                print(
                    "Kept exited before it started "
                    f"(exit code {process.returncode}). Check the message above.",
                    file=sys.stderr,
                )
                return 1
            if is_kept(chosen):
                print(f"Kept is running at {url}")
                print(
                    "Leave this window open while you use it. "
                    "Close the window or press Ctrl+C to stop."
                )
                webbrowser.open(url)
                process.wait()
                return 0
            time.sleep(0.2)
        print("Kept did not answer in time. Stopping it.", file=sys.stderr)
        process.terminate()
        return 1
    except KeyboardInterrupt:
        print("\nStopping Kept ...")
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
