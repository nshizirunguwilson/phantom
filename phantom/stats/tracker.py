"""Blocked-domain counters: today / this week / all-time.

Rollover is implicit: per-day counts live in a ``history`` map keyed by date,
so "today" and "this week" are always derived from the calendar rather than
reset by a timer. ``all_time`` is a running total that never resets.

The daemon holds one Tracker instance, increments it in-memory on every block,
and flushes to stats.json periodically (writing on every DNS query would be far
too slow). The CLI reads live numbers over the control socket, or falls back to
stats.json when the daemon is not running.
"""

from __future__ import annotations

import csv
import datetime as dt
import threading
import time

from ..storage import store

HISTORY_DAYS = 90  # retained for export; all-time total is independent


def _today_str() -> str:
    return dt.date.today().isoformat()


def _week_dates() -> list[str]:
    """Dates (ISO strings) from Monday of the current week through today."""
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    return [(monday + dt.timedelta(days=i)).isoformat()
            for i in range((today - monday).days + 1)]


class Tracker:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dirty = False
        self._data = store.read_json(store.stats_path(), {})
        self._data.setdefault("all_time", 0)
        self._data.setdefault("history", {})

    # --- mutation ---------------------------------------------------------

    def increment(self, n: int = 1) -> None:
        with self._lock:
            day = _today_str()
            hist = self._data["history"]
            hist[day] = hist.get(day, 0) + n
            self._data["all_time"] += n
            self._dirty = True

    def _prune(self) -> None:
        cutoff = (dt.date.today() - dt.timedelta(days=HISTORY_DAYS)).isoformat()
        hist = self._data["history"]
        for day in [d for d in hist if d < cutoff]:
            del hist[day]

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            self._prune()
            # Re-read foreign keys (e.g. blocklist_last_update) so the updater
            # and tracker don't clobber each other in stats.json.
            disk = store.read_json(store.stats_path(), {})
            disk.update(self._data)
            store.write_json(store.stats_path(), disk)
            self._data = disk
            self._dirty = False

    # --- reads ------------------------------------------------------------

    def snapshot(self) -> dict:
        with self._lock:
            hist = self._data["history"]
            today = hist.get(_today_str(), 0)
            week = sum(hist.get(d, 0) for d in _week_dates())
            return {
                "today": today,
                "week": week,
                "all_time": self._data["all_time"],
                "blocklist_last_update": self._data.get("blocklist_last_update"),
                "blocklist_count": self._data.get("blocklist_count"),
            }

    def history(self) -> dict[str, int]:
        with self._lock:
            return dict(self._data["history"])


# --- background flushing (daemon side) ------------------------------------

def start_flusher(tracker: Tracker, interval: int = 5) -> threading.Event:
    """Spawn a daemon thread that flushes the tracker every ``interval`` s."""
    stop = threading.Event()

    def _loop() -> None:
        while not stop.wait(interval):
            tracker.flush()
        tracker.flush()

    threading.Thread(target=_loop, daemon=True, name="phantom-stats").start()
    return stop


# --- read-only snapshot for the CLI when no daemon is running -------------

def read_snapshot() -> dict:
    return Tracker().snapshot()


# --- export ---------------------------------------------------------------

def export_json(dest) -> None:
    store.write_json(dest, Tracker().history())


def export_csv(dest) -> None:
    hist = Tracker().history()
    with open(dest, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["date", "blocked"])
        for day in sorted(hist):
            writer.writerow([day, hist[day]])
