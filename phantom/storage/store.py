"""Central storage: paths, settings.json, DNS profiles.

Ownership model (see README):
  * User-owned (written by the CLI, read by the daemon):
        settings.json, blocklist_custom.txt, whitelist.txt
  * Daemon-owned (written by the daemon, read by the CLI/socket):
        blocklist.txt, stats.json, logs/, phantom.sock

The daemon runs as root via a LaunchDaemon and therefore cannot rely on
``~`` resolving to the installing user's home. The plist passes PHANTOM_HOME
so both contexts agree on the same directory.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

LABEL = "com.wilsonn.phantom"

# AdGuard defaults (spec §7, §9).
DEFAULT_UPSTREAM = "94.140.14.14"
DEFAULT_UPSTREAM_FALLBACK = "94.140.15.15"

DEFAULT_SETTINGS: dict[str, Any] = {
    "upstream": DEFAULT_UPSTREAM,
    "upstream_fallback": DEFAULT_UPSTREAM_FALLBACK,
    "notify": True,
    "active_profile": "adguard",
    "profiles": {
        "adguard": {"dns": DEFAULT_UPSTREAM},
    },
    # The port the proxy binds. 53 in production; overridable for local tests.
    "port": 53,
}


def config_dir() -> Path:
    """Resolve ~/.phantom, honouring PHANTOM_HOME (set by the LaunchDaemon)."""
    env = os.environ.get("PHANTOM_HOME")
    if env:
        return Path(env)
    return Path.home() / ".phantom"


# --- path helpers ---------------------------------------------------------

def settings_path() -> Path:
    return config_dir() / "settings.json"


def blocklist_path() -> Path:
    return config_dir() / "blocklist.txt"


def custom_blocklist_path() -> Path:
    return config_dir() / "blocklist_custom.txt"


def whitelist_path() -> Path:
    return config_dir() / "whitelist.txt"


def stats_path() -> Path:
    return config_dir() / "stats.json"


def logs_dir() -> Path:
    return config_dir() / "logs"


def socket_path() -> Path:
    return config_dir() / "phantom.sock"


def plist_path() -> Path:
    """System LaunchDaemon location (root-owned, port 53 needs root)."""
    return Path("/Library/LaunchDaemons") / f"{LABEL}.plist"


def ensure_dirs() -> None:
    config_dir().mkdir(parents=True, exist_ok=True)
    logs_dir().mkdir(parents=True, exist_ok=True)


# --- atomic JSON I/O ------------------------------------------------------

def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
        # mkstemp creates 0600; relax to 0644 so state written by the root
        # daemon stays readable by the human user's CLI.
        os.chmod(path, 0o644)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path: Path, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: Path, data: Any) -> None:
    _atomic_write(path, json.dumps(data, indent=2, sort_keys=True))


# --- settings -------------------------------------------------------------

def load_settings() -> dict[str, Any]:
    data = read_json(settings_path(), {})
    merged = {**DEFAULT_SETTINGS, **data}
    # Make sure nested profiles always include the default.
    if "adguard" not in merged.get("profiles", {}):
        merged.setdefault("profiles", {})["adguard"] = {"dns": DEFAULT_UPSTREAM}
    return merged


def save_settings(settings: dict[str, Any]) -> None:
    write_json(settings_path(), settings)


def get_setting(key: str, default: Any = None) -> Any:
    return load_settings().get(key, default)


def set_setting(key: str, value: Any) -> None:
    settings = load_settings()
    settings[key] = value
    save_settings(settings)


# --- DNS profiles ---------------------------------------------------------

def list_profiles() -> dict[str, dict[str, Any]]:
    return load_settings().get("profiles", {})


def active_profile() -> str:
    return load_settings().get("active_profile", "adguard")


def save_profile(name: str, dns: str) -> None:
    settings = load_settings()
    settings.setdefault("profiles", {})[name] = {"dns": dns}
    save_settings(settings)


def use_profile(name: str) -> dict[str, Any]:
    settings = load_settings()
    profiles = settings.get("profiles", {})
    if name not in profiles:
        raise KeyError(name)
    settings["active_profile"] = name
    # The active profile's DNS becomes the upstream the proxy forwards to.
    settings["upstream"] = profiles[name]["dns"]
    save_settings(settings)
    return profiles[name]
