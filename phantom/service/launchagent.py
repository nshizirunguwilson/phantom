"""Install / manage the Phantom LaunchDaemon.

Phantom runs as root so it can bind port 53 and change system DNS, so it is a
*LaunchDaemon* (``/Library/LaunchDaemons``), not a per-user LaunchAgent —
LaunchAgents can't run as root. The label is unchanged: ``com.wilsonn.phantom``.

All functions here assume they're already running as root; the CLI elevates via
``sudo`` once during install/uninstall/start/stop.
"""

from __future__ import annotations

import os
import pwd
import subprocess
import sys
from pathlib import Path

from ..storage import store

LABEL = store.LABEL
SERVICE_TARGET = f"system/{LABEL}"


# --- locating things ------------------------------------------------------

def program_args() -> list[str]:
    """The ProgramArguments for the daemon — independent of root's PATH.

    For a PyInstaller binary, sys.executable *is* phantom. For a pip/venv
    install, invoke the module via the same interpreter so it resolves the
    package without relying on a ``phantom`` script being on PATH.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "run"]
    return [sys.executable, "-m", "phantom.main", "run"]


def _template_path() -> Path:
    packaged = Path(__file__).resolve().parent.parent / "assets" / \
        "com.wilsonn.phantom.plist.template"
    if packaged.exists():
        return packaged
    return Path(__file__).resolve().parents[2] / "assets" / \
        "com.wilsonn.phantom.plist.template"


def invoking_user() -> str:
    """The human user, even when we're running under sudo."""
    return os.environ.get("SUDO_USER") or pwd.getpwuid(os.getuid()).pw_name


def user_phantom_home(user: str | None = None) -> Path:
    user = user or invoking_user()
    return Path(pwd.getpwnam(user).pw_dir) / ".phantom"


# --- plist rendering ------------------------------------------------------

def render_plist(home: Path, user: str) -> str:
    logs = home / "logs"
    args_xml = "\n".join(f"        <string>{a}</string>" for a in program_args())
    return _template_path().read_text(encoding="utf-8").format(
        label=LABEL,
        program_args=args_xml,
        phantom_home=str(home),
        phantom_user=user,
        stdout_log=str(logs / "daemon.out.log"),
        stderr_log=str(logs / "daemon.err.log"),
    )


# --- launchctl wrappers (require root) ------------------------------------

def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install() -> None:
    user = invoking_user()
    home = user_phantom_home(user)
    home.mkdir(parents=True, exist_ok=True)
    (home / "logs").mkdir(parents=True, exist_ok=True)
    # Keep config dir owned by the human user (CLI writes there).
    pw = pwd.getpwnam(user)
    for p in (home, home / "logs"):
        os.chown(p, pw.pw_uid, pw.pw_gid)

    plist = store.plist_path()
    plist.write_text(render_plist(home, user), encoding="utf-8")
    os.chown(plist, 0, 0)            # root:wheel
    os.chmod(plist, 0o644)

    # Modern bootstrap; fall back to legacy load on older macOS.
    res = _launchctl("bootstrap", "system", str(plist))
    if res.returncode != 0:
        _launchctl("load", "-w", str(plist))


def uninstall() -> None:
    _launchctl("bootout", SERVICE_TARGET)
    plist = store.plist_path()
    if plist.exists():
        _launchctl("unload", "-w", str(plist))  # harmless if already booted out
        plist.unlink(missing_ok=True)


def start() -> None:
    plist = store.plist_path()
    res = _launchctl("bootstrap", "system", str(plist))
    if res.returncode != 0:
        # Already bootstrapped — kick it to (re)start.
        _launchctl("kickstart", SERVICE_TARGET)


def stop() -> None:
    _launchctl("bootout", SERVICE_TARGET)


def restart() -> None:
    res = _launchctl("kickstart", "-k", SERVICE_TARGET)
    if res.returncode != 0:
        start()


def is_installed() -> bool:
    return store.plist_path().exists()
