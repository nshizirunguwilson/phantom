"""Manage the user's custom blocklist and whitelist (user-owned files)."""

from __future__ import annotations

from pathlib import Path

from ..storage import store
from .loader import _clean_domain


def _read_set(path: Path) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out, seen = [], set()
    for line in lines:
        d = _clean_domain(line)
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return out


def _write_set(path: Path, domains: list[str]) -> None:
    store.ensure_dirs()
    path.write_text("\n".join(domains) + ("\n" if domains else ""), encoding="utf-8")


# --- custom blocklist -----------------------------------------------------

def list_custom() -> list[str]:
    return _read_set(store.custom_blocklist_path())


def add_custom(domain: str) -> bool:
    """Add a domain to the custom blocklist. Returns True if newly added."""
    d = _clean_domain(domain)
    if not d:
        raise ValueError(f"invalid domain: {domain!r}")
    items = list_custom()
    if d in items:
        return False
    items.append(d)
    _write_set(store.custom_blocklist_path(), items)
    return True


def remove_custom(domain: str) -> bool:
    """Remove from custom blocklist; if not present, whitelist it instead."""
    d = _clean_domain(domain)
    if not d:
        raise ValueError(f"invalid domain: {domain!r}")
    items = list_custom()
    if d in items:
        items.remove(d)
        _write_set(store.custom_blocklist_path(), items)
        return True
    # Not a custom entry — it must live in the base list, so whitelist it.
    add_whitelist(d)
    return False


# --- whitelist ------------------------------------------------------------

def list_whitelist() -> list[str]:
    return _read_set(store.whitelist_path())


def add_whitelist(domain: str) -> bool:
    d = _clean_domain(domain)
    if not d:
        raise ValueError(f"invalid domain: {domain!r}")
    items = list_whitelist()
    if d in items:
        return False
    items.append(d)
    _write_set(store.whitelist_path(), items)
    return True


def remove_whitelist(domain: str) -> bool:
    d = _clean_domain(domain)
    if not d:
        raise ValueError(f"invalid domain: {domain!r}")
    items = list_whitelist()
    if d not in items:
        return False
    items.remove(d)
    _write_set(store.whitelist_path(), items)
    return True
