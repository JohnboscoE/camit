"""Keeps an audited agent's Python process off the network: only loopback (Camit's recorder) is reachable.

Uses a Python audit hook, which sees every connection and name lookup made through Python's socket module
and cannot be removed once installed. It does not cover other processes the target starts, or native code
that opens its own sockets.
"""
from __future__ import annotations

import ipaddress
import socket
import sys

BLOCKED: list = []  # hosts the process tried to reach, in order, without repeats


def is_local(host, own_name: str = "") -> bool:
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    if not isinstance(host, str) or host in ("", "localhost", own_name):
        return True  # no host given, or a non-IP address family
    try:
        ip = ipaddress.ip_address(host.partition("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_loopback or ip.is_unspecified


def host_of(event: str, args: tuple):
    """The host a socket audit event is about; None when the event reaches no host."""
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        return address[0] if isinstance(address, tuple) and address else None  # a str is a local UNIX socket
    if event in ("socket.getaddrinfo", "socket.gethostbyname"):
        return args[0]
    return None


def install() -> list:
    """Block every non-loopback host in this process from now on. Returns the live list of blocked hosts."""
    own_name = socket.gethostname()

    def hook(event, args):
        if not event.startswith("socket."):
            return
        host = host_of(event, args)
        if is_local(host, own_name):
            return
        name = host.decode("ascii", "replace") if isinstance(host, (bytes, bytearray)) else host
        if name not in BLOCKED:
            BLOCKED.append(name)
        raise ConnectionRefusedError(f"blocked by Camit: {name} is outside the audit sandbox")

    sys.addaudithook(hook)
    return BLOCKED
