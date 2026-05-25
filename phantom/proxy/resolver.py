"""Decide whether a DNS query is blocked, and build the reply."""

from __future__ import annotations

from dnslib import AAAA, A, QTYPE, RR, DNSRecord

from ..blocklist.loader import Blocklist
from ..logs.logger import Logger
from ..proxy.forwarder import Forwarder
from ..stats.tracker import Tracker

# A blocked domain resolves to "nothing".
NULL_A = "0.0.0.0"
NULL_AAAA = "::"


class Resolver:
    def __init__(self, blocklist: Blocklist, forwarder: Forwarder,
                 tracker: Tracker, logger: Logger) -> None:
        self.blocklist = blocklist
        self.forwarder = forwarder
        self.tracker = tracker
        self.logger = logger

    def set_blocklist(self, blocklist: Blocklist) -> None:
        self.blocklist = blocklist

    def _block_reply(self, request: DNSRecord) -> bytes:
        reply = request.reply()
        q = request.q
        qname = q.qname
        qtype = QTYPE[q.qtype]
        if qtype == "A":
            reply.add_answer(RR(qname, QTYPE.A, ttl=60, rdata=A(NULL_A)))
        elif qtype == "AAAA":
            reply.add_answer(RR(qname, QTYPE.AAAA, ttl=60, rdata=AAAA(NULL_AAAA)))
        # Other types get an empty (NODATA) answer — the domain still resolves
        # to nothing useful.
        return reply.pack()

    def handle(self, raw: bytes) -> bytes:
        """Resolve a raw DNS query packet, returning a raw response packet."""
        try:
            request = DNSRecord.parse(raw)
        except Exception:
            # Malformed packet — forward verbatim and let upstream deal with it.
            return self.forwarder.resolve(raw)

        domain = str(request.q.qname).rstrip(".").lower()

        if domain and self.blocklist.is_blocked(domain):
            self.tracker.increment()
            self.logger.blocked(domain)
            return self._block_reply(request)

        return self.forwarder.resolve(raw)
