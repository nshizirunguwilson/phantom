"""Load and parse blocklist / whitelist files into a fast lookup structure."""

from __future__ import annotations

from pathlib import Path

from ..storage import store


def _clean_domain(raw: str) -> str | None:
    """Normalise a single token into a bare domain, or None if not one."""
    d = raw.strip().lower().rstrip(".")
    if not d or d.startswith("#"):
        return None
    # Strip an inline comment.
    d = d.split("#", 1)[0].strip()
    if not d or "/" in d or " " in d:
        return None
    return d


def parse_hosts(text: str) -> set[str]:
    """Parse hosts-format *or* plain-domain-per-line content into a domain set.

    Accepts lines like ``0.0.0.0 ads.example.com``, ``127.0.0.1 x.com``, or a
    bare ``ads.example.com``. Localhost mappings (``localhost`` etc.) are dropped.
    """
    domains: set[str] = set()
    skip = {"localhost", "localhost.localdomain", "local",
            "broadcasthost", "ip6-localhost", "ip6-loopback", "0.0.0.0"}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        # hosts format: "<ip> <domain> [domain...]"; plain: "<domain>"
        candidates = parts[1:] if parts[0] in ("0.0.0.0", "127.0.0.1") else parts
        for token in candidates:
            d = _clean_domain(token)
            if d and d not in skip:
                domains.add(d)
    return domains


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


class Blocklist:
    """In-memory blocklist with subdomain-aware matching."""

    def __init__(self, blocked: set[str], whitelisted: set[str]) -> None:
        self._blocked = blocked
        self._whitelisted = whitelisted

    def __len__(self) -> int:
        return len(self._blocked)

    @staticmethod
    def _suffixes(domain: str):
        """Yield the domain and each parent domain (sub.a.com -> a.com -> com)."""
        labels = domain.lower().rstrip(".").split(".")
        for i in range(len(labels) - 1):
            yield ".".join(labels[i:])
        if labels:
            yield labels[-1]

    def _matches(self, domain: str, table: set[str]) -> bool:
        return any(s in table for s in self._suffixes(domain))

    def is_blocked(self, domain: str) -> bool:
        if self._matches(domain, self._whitelisted):
            return False
        return self._matches(domain, self._blocked)


def load() -> Blocklist:
    """Merge base list + custom additions, minus the whitelist, in memory."""
    blocked = parse_hosts(_read(store.blocklist_path()))
    blocked |= parse_hosts(_read(store.custom_blocklist_path()))
    whitelisted = parse_hosts(_read(store.whitelist_path()))
    return Blocklist(blocked, whitelisted)
