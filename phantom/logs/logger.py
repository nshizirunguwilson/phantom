"""Daily log files with a 30-day rolling window.

Writes are pushed onto a queue and drained by a single background thread so the
DNS hot path never blocks on disk I/O.
"""

from __future__ import annotations

import datetime as dt
import queue
import threading

from ..storage import store

RETENTION_DAYS = 30


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _logfile_for(day: dt.date):
    return store.logs_dir() / f"{day.isoformat()}.log"


class Logger:
    def __init__(self) -> None:
        self._q: "queue.Queue[str | None]" = queue.Queue()
        self._thread = threading.Thread(target=self._drain, daemon=True,
                                        name="phantom-logger")
        self._started = False

    def start(self) -> None:
        if not self._started:
            store.ensure_dirs()
            self.purge_old()
            self._thread.start()
            self._started = True

    def _drain(self) -> None:
        while True:
            line = self._q.get()
            if line is None:
                return
            day = dt.date.today()
            try:
                with open(_logfile_for(day), "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass

    def _emit(self, message: str) -> None:
        line = f"[{_now()}] {message}"
        if self._started:
            self._q.put(line)
        else:  # synchronous fallback (e.g. one-off CLI use)
            store.ensure_dirs()
            with open(_logfile_for(dt.date.today()), "a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def blocked(self, domain: str) -> None:
        self._emit(f"Blocked: {domain}")

    def event(self, message: str) -> None:
        self._emit(message)

    def stop(self) -> None:
        if self._started:
            self._q.put(None)

    def purge_old(self) -> None:
        cutoff = dt.date.today() - dt.timedelta(days=RETENTION_DAYS)
        try:
            for f in store.logs_dir().glob("*.log"):
                try:
                    day = dt.date.fromisoformat(f.stem)
                except ValueError:
                    continue
                if day < cutoff:
                    f.unlink(missing_ok=True)
        except FileNotFoundError:
            pass


def read_recent(days: int = RETENTION_DAYS) -> list[str]:
    """Return log lines from the last ``days`` days, oldest first."""
    cutoff = dt.date.today() - dt.timedelta(days=days)
    lines: list[str] = []
    try:
        files = sorted(store.logs_dir().glob("*.log"))
    except FileNotFoundError:
        return lines
    for f in files:
        try:
            day = dt.date.fromisoformat(f.stem)
        except ValueError:
            continue
        if day < cutoff:
            continue
        try:
            lines.extend(f.read_text(encoding="utf-8").splitlines())
        except OSError:
            continue
    return lines
