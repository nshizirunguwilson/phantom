"""Native macOS notifications via osascript (no third-party dependency)."""

from __future__ import annotations

import shutil
import subprocess


def notify(message: str, title: str = "Phantom") -> None:
    """Best-effort desktop notification; silently no-ops if unavailable."""
    osascript = shutil.which("osascript")
    if not osascript:
        return
    # Escape double quotes for the AppleScript string literals.
    msg = message.replace('"', '\\"')
    ttl = title.replace('"', '\\"')
    script = f'display notification "{msg}" with title "{ttl}"'
    try:
        subprocess.run([osascript, "-e", script],
                       capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
