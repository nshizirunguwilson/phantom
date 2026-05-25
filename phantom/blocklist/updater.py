"""Download and refresh the Steven Black unified hosts list."""

from __future__ import annotations

import time

import requests

from ..storage import store

STEVEN_BLACK_URL = (
    "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"
)
UPDATE_INTERVAL = 7 * 24 * 60 * 60  # 7 days, in seconds


def _state() -> dict:
    return store.read_json(store.stats_path(), {})


def last_update() -> float | None:
    return _state().get("blocklist_last_update")


def is_stale() -> bool:
    ts = last_update()
    if ts is None:
        return True
    return (time.time() - ts) >= UPDATE_INTERVAL


def _record_update(count: int) -> None:
    state = _state()
    state["blocklist_last_update"] = time.time()
    state["blocklist_count"] = count
    store.write_json(store.stats_path(), state)


def update(force: bool = False, timeout: int = 30) -> int:
    """Download the list if stale (or forced). Returns the domain count.

    Writes ``blocklist.txt`` (daemon-owned). Raises on network failure so the
    caller can keep the previous list rather than clobbering it.
    """
    if not force and not is_stale():
        from .loader import parse_hosts
        try:
            return len(parse_hosts(store.blocklist_path().read_text("utf-8")))
        except FileNotFoundError:
            pass  # No file yet — fall through and download.

    resp = requests.get(STEVEN_BLACK_URL, timeout=timeout)
    resp.raise_for_status()
    text = resp.text

    store.ensure_dirs()
    # Write via the atomic helper so a partial download never wins.
    store.blocklist_path().parent.mkdir(parents=True, exist_ok=True)
    tmp = store.blocklist_path().with_suffix(".txt.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(store.blocklist_path())

    from .loader import parse_hosts
    count = len(parse_hosts(text))
    _record_update(count)
    return count
