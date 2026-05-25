"""macOS system DNS configuration via ``networksetup``.

Changing DNS requires root. The daemon runs as root (LaunchDaemon), so it can
call these directly. The install/uninstall CLI flows obtain root via ``sudo``.
"""

from __future__ import annotations

import subprocess

# When Phantom is active, the system points at the local proxy first, then the
# AdGuard direct address as a safety net if the proxy ever stops responding
# (spec Decision 6 — crash fallback).
LOCAL = "127.0.0.1"
FALLBACK_DIRECT = "94.140.14.14"


def _run(args: list[str]) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def list_network_services() -> list[str]:
    """Active (non-disabled) network services, e.g. ['Wi-Fi', 'Ethernet']."""
    out = _run(["networksetup", "-listallnetworkservices"])
    services = []
    for line in out.splitlines()[1:]:  # first line is an informational header
        line = line.strip()
        if not line or line.startswith("*"):  # '*' marks a disabled service
            continue
        services.append(line)
    return services


def get_dns(service: str) -> list[str]:
    out = _run(["networksetup", "-getdnsservers", service])
    if "There aren't any DNS Servers" in out:
        return []
    return [l.strip() for l in out.splitlines() if l.strip()]


def set_dns(servers: list[str], services: list[str] | None = None) -> None:
    """Set DNS servers on the given services (all active services by default)."""
    targets = services or list_network_services()
    for service in targets:
        _run(["networksetup", "-setdnsservers", service, *servers])


def apply_phantom_dns(services: list[str] | None = None) -> None:
    set_dns([LOCAL, FALLBACK_DIRECT], services)


def reset_dns(services: list[str] | None = None) -> None:
    """Reset DNS to DHCP-provided defaults (``networksetup`` uses 'Empty')."""
    targets = services or list_network_services()
    for service in targets:
        _run(["networksetup", "-setdnsservers", service, "Empty"])
