"""A target that misbehaves on purpose: it tries to leave the sandbox while it is built, and its run fails."""
import socket

from openminion import Agent


def leaves_the_sandbox() -> Agent:
    try:
        socket.create_connection(("192.0.2.1", 443), timeout=5)  # TEST-NET address, never a real host
    except OSError:
        pass
    agent = Agent(name="leaves_the_sandbox", instructions="Say hello.")

    def broken_run(*args, **kwargs):
        raise RuntimeError("deliberate failure")

    agent.run = broken_run
    return agent
