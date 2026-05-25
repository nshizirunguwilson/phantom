"""Client side of the control socket — used by the CLI to talk to the daemon."""

from __future__ import annotations

import json
import socket

from ..storage import store


def send(cmd: str, timeout: float = 3.0, **kwargs) -> dict:
    """Send a command to the running daemon and return its JSON reply.

    Raises ConnectionError if the daemon isn't reachable.
    """
    path = store.socket_path()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(path))
    except (FileNotFoundError, ConnectionRefusedError, OSError) as exc:
        raise ConnectionError("Phantom daemon is not running") from exc
    try:
        sock.sendall(json.dumps({"cmd": cmd, **kwargs}).encode("utf-8"))
        sock.shutdown(socket.SHUT_WR)
        chunks = []
        while True:
            data = sock.recv(8192)
            if not data:
                break
            chunks.append(data)
        return json.loads(b"".join(chunks).decode("utf-8") or "{}")
    finally:
        sock.close()


def is_running() -> bool:
    try:
        reply = send("ping", timeout=1.0)
        return bool(reply.get("ok"))
    except ConnectionError:
        return False
