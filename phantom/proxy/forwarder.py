"""Forward clean DNS queries to the upstream resolver, with fallback."""

from __future__ import annotations

import socket


class Forwarder:
    def __init__(self, primary: str, fallback: str | None = None,
                 port: int = 53, timeout: float = 3.0) -> None:
        self.primary = primary
        self.fallback = fallback
        self.port = port
        self.timeout = timeout

    def _query(self, server: str, raw: bytes) -> bytes:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(self.timeout)
            sock.sendto(raw, (server, self.port))
            data, _ = sock.recvfrom(4096)
            return data

    def resolve(self, raw: bytes) -> bytes:
        """Send the raw query upstream; fall back on the secondary on failure."""
        try:
            return self._query(self.primary, raw)
        except OSError:
            if self.fallback:
                return self._query(self.fallback, raw)
            raise
