"""Detect the active network interface / SSID and watch for changes."""

from __future__ import annotations

import subprocess
import threading
import time

import psutil


def active_interface() -> str | None:
    """Return the name of the interface that currently has traffic/an address."""
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()
    best = None
    for name, st in stats.items():
        if not st.isup or name.startswith("lo"):
            continue
        if name in addrs and any(getattr(a, "address", "") for a in addrs[name]):
            # Prefer en0/en1 (Wi-Fi/Ethernet) over virtual interfaces.
            if best is None or name.startswith("en"):
                best = name
    return best


def wifi_ssid() -> str | None:
    """Current Wi-Fi SSID via networksetup (None if not on Wi-Fi)."""
    try:
        out = subprocess.run(
            ["networksetup", "-getairportnetwork", "en0"],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    # Format: "Current Wi-Fi Network: <SSID>"
    if ":" in out and "not associated" not in out.lower():
        return out.split(":", 1)[1].strip() or None
    return None


def describe_network() -> str:
    ssid = wifi_ssid()
    if ssid:
        return f"Wi-Fi — {ssid}"
    iface = active_interface()
    return iface or "unknown"


def _fingerprint() -> tuple:
    """A value that changes whenever the network does (interface + addresses)."""
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    return tuple(sorted(
        (name, getattr(a, "address", ""))
        for name, lst in addrs.items()
        for a in lst
        if name in stats and stats[name].isup and not name.startswith("lo")
    ))


def watch(on_change, interval: int = 5, stop=None) -> None:
    """Block, calling ``on_change()`` whenever the network fingerprint changes."""
    last = _fingerprint()
    while stop is None or not stop.is_set():
        time.sleep(interval)
        current = _fingerprint()
        if current != last:
            last = current
            try:
                on_change()
            except Exception:
                pass


def start_watch(on_change, interval: int = 5) -> threading.Event:
    stop = threading.Event()
    threading.Thread(
        target=watch, args=(on_change, interval, stop),
        daemon=True, name="phantom-netwatch",
    ).start()
    return stop
