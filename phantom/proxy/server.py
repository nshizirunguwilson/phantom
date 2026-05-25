"""The Phantom daemon: UDP DNS proxy + Unix control socket.

`phantom run` (invoked by the LaunchDaemon) calls :func:`run`. Everything the
proxy needs lives on one :class:`Daemon` instance so the control socket can
mutate live state (reload the blocklist, return stats) without restarting.
"""

from __future__ import annotations

import json
import os
import pwd
import socket
import socketserver
import threading
import time

from .. import blocklist as _blocklist_pkg  # noqa: F401  (namespace marker)
from ..blocklist import loader as blocklist_loader
from ..blocklist import updater as blocklist_updater
from ..logs.logger import Logger
from ..stats import tracker as stats
from ..storage import store
from .forwarder import Forwarder
from .resolver import Resolver

LISTEN_ADDR = "127.0.0.1"


class _UDPHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        data, sock = self.request
        try:
            response = self.server.daemon.resolver.handle(data)
            sock.sendto(response, self.client_address)
        except Exception:  # never let one bad query kill the worker
            pass


class _ThreadingUDPServer(socketserver.ThreadingUDPServer):
    allow_reuse_address = True
    daemon_threads = True
    daemon = None  # set to the Daemon instance below


class Daemon:
    def __init__(self) -> None:
        self.settings = store.load_settings()
        self.port = int(self.settings.get("port", 53))
        self.logger = Logger()
        self.tracker = stats.Tracker()
        self.forwarder = Forwarder(
            primary=self.settings.get("upstream", store.DEFAULT_UPSTREAM),
            fallback=self.settings.get("upstream_fallback",
                                       store.DEFAULT_UPSTREAM_FALLBACK),
        )
        self.resolver = Resolver(
            blocklist=blocklist_loader.load(),
            forwarder=self.forwarder,
            tracker=self.tracker,
            logger=self.logger,
        )
        self._udp: _ThreadingUDPServer | None = None
        self._stop_flusher = None
        self._started_at = time.time()

    # --- live mutation (driven by the control socket) ---------------------

    def reload(self) -> int:
        """Re-read settings + blocklist files into memory."""
        self.settings = store.load_settings()
        self.forwarder.primary = self.settings.get("upstream", store.DEFAULT_UPSTREAM)
        self.forwarder.fallback = self.settings.get(
            "upstream_fallback", store.DEFAULT_UPSTREAM_FALLBACK)
        bl = blocklist_loader.load()
        self.resolver.set_blocklist(bl)
        self.logger.event(f"Reloaded blocklist ({len(bl)} domains)")
        return len(bl)

    def status(self) -> dict:
        snap = self.tracker.snapshot()
        try:
            from ..utils import network
            net = network.describe_network()
        except Exception:
            net = "unknown"
        return {
            **snap,
            "status": "active",
            "port": self.port,
            "upstream": self.forwarder.primary,
            "upstream_fallback": self.forwarder.fallback,
            "active_profile": self.settings.get("active_profile"),
            "blocklist_count": len(self.resolver.blocklist),
            "network": net,
            "uptime": int(time.time() - self._started_at),
        }

    def _on_network_change(self) -> None:
        from ..dns import mac
        from ..utils import notify
        try:
            mac.apply_phantom_dns()
            desc = ""
            try:
                from ..utils import network
                desc = network.describe_network()
            except Exception:
                pass
            self.logger.event(f"Network changed → DNS reapplied ({desc})")
            if self.settings.get("notify", True) and desc:
                notify.notify(f"DNS reapplied — {desc}")
        except Exception as exc:
            self.logger.event(f"Network change handling failed: {exc}")

    # --- control socket ---------------------------------------------------

    def _handle_control(self, payload: dict) -> dict:
        cmd = payload.get("cmd")
        if cmd == "ping":
            return {"ok": True, "pong": True}
        if cmd == "stats":
            return {"ok": True, **self.tracker.snapshot()}
        if cmd == "status":
            return {"ok": True, **self.status()}
        if cmd == "reload":
            return {"ok": True, "count": self.reload()}
        if cmd == "update_blocklist":
            try:
                count = blocklist_updater.update(force=payload.get("force", False))
                self.reload()
                return {"ok": True, "count": count}
            except Exception as exc:  # network failure, etc.
                return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": f"unknown command: {cmd!r}"}

    def _serve_control(self) -> None:
        path = store.socket_path()
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(path))
        os.chmod(str(path), 0o600)
        # When we run as root (LaunchDaemon), the human user must still be able
        # to connect, so hand ownership of the socket to them.
        owner = os.environ.get("PHANTOM_USER")
        if owner and os.geteuid() == 0:
            try:
                pw = pwd.getpwnam(owner)
                os.chown(str(path), pw.pw_uid, pw.pw_gid)
            except (KeyError, OSError):
                pass
        srv.listen(8)
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                break
            with conn:
                try:
                    raw = conn.recv(8192)
                    payload = json.loads(raw.decode("utf-8") or "{}")
                    reply = self._handle_control(payload)
                except Exception as exc:
                    reply = {"ok": False, "error": str(exc)}
                conn.sendall(json.dumps(reply).encode("utf-8"))

    # --- lifecycle --------------------------------------------------------

    def run(self) -> None:
        store.ensure_dirs()
        self.logger.start()

        # Refresh the blocklist if it's missing or older than 7 days.
        try:
            if blocklist_updater.is_stale():
                count = blocklist_updater.update()
                self.reload()
                self.logger.event(f"Blocklist updated ({count} domains)")
        except Exception as exc:
            self.logger.event(f"Blocklist update failed: {exc}")

        self._stop_flusher = stats.start_flusher(self.tracker)
        threading.Thread(target=self._serve_control, daemon=True,
                         name="phantom-control").start()

        # Re-apply system DNS whenever the network changes (spec §6.2). Only in
        # production (port 53 / running as root); skipped in local test mode.
        if self.port == 53:
            from ..utils import network
            network.start_watch(self._on_network_change)

        self.logger.event(f"Phantom proxy listening on {LISTEN_ADDR}:{self.port}")
        self._udp = _ThreadingUDPServer((LISTEN_ADDR, self.port), _UDPHandler)
        self._udp.daemon = self
        try:
            self._udp.serve_forever()
        finally:
            self.tracker.flush()
            self.logger.stop()


def run() -> None:
    Daemon().run()
