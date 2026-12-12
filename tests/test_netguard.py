import os
import subprocess
import sys
from pathlib import Path

from camit import netguard

ROOT = Path(__file__).resolve().parents[1]


def test_only_loopback_is_local():
    for host in ("127.0.0.1", "localhost", "::1", "0.0.0.0", "", None, b"127.0.0.1", "::ffff:127.0.0.1"):
        assert netguard.is_local(host), host
    for host in ("api.openai.com", "8.8.8.8", "192.168.1.5", b"example.com", "127.0.0.1.example.com", "::ffff:8.8.8.8"):
        assert not netguard.is_local(host), host


def test_guard_blocks_the_network_but_not_the_recorder():
    """In a subprocess, because the guard cannot be removed once installed."""
    code = """
import socket, urllib.request
from camit import netguard
blocked = netguard.install()
server = socket.create_server(("127.0.0.1", 0))
socket.create_connection(server.getsockname(), timeout=5).close()
assert blocked == []
for attempt in (lambda: socket.create_connection(("192.0.2.1", 443), timeout=5),
                lambda: urllib.request.urlopen("https://api.example.com/v1", timeout=5)):
    try:
        attempt()
    except OSError as e:
        assert "blocked by Camit" in str(e), e
    else:
        raise SystemExit("not blocked")
assert blocked == ["192.0.2.1", "api.example.com"], blocked
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
