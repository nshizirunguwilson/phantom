# 👻 Phantom

**Silent DNS manager for macOS.** Blocks ads and trackers at the network level,
starts on every login, and never bothers you after setup.

Phantom runs a local DNS proxy at `127.0.0.1`. Every DNS query from every app on
your Mac passes through it first: blocked domains get a null response, clean
queries are forwarded to AdGuard upstream. Every block is counted and logged.

```
$ phantom stats
🛡  Phantom — Blocked Stats
 Today:         1,243 domains blocked
 This week:     8,721 domains blocked
 All-time:     94,302 domains blocked
 ──────────────────────────────
 DNS:           94.140.14.14 (127.0.0.1)
 Network:       Wi-Fi — CANALBOX-44F8-2G
 Status:        🟢 Active
```

## Install

```bash
pip install phantom-dns
phantom install      # asks for your Mac password once
```

`phantom install` downloads the Steven Black blocklist, registers Phantom as a
root LaunchDaemon (needed to bind port 53 and change system DNS), and points
your DNS at `127.0.0.1` with AdGuard as a direct fallback.

After that, Phantom starts automatically on every login. You never need to enter
your password again until `phantom uninstall`.

## How it works

```
Any app on your Mac
        │  DNS query (e.g. ads.google.com)
        ▼
Phantom proxy (127.0.0.1:53)
        │
   ┌────┴─────┐
 BLOCKED   NOT BLOCKED
   │           │
 0.0.0.0   forward to AdGuard
 counter++    (94.140.14.14)
 log entry  real response
```

### Architecture notes

- **Root daemon vs. user CLI.** The proxy runs as **root** (port 53 + system DNS
  require it); your `phantom` commands run as **you**. They communicate over a
  Unix control socket at `~/.phantom/phantom.sock` (mode `0600`). This lets
  `phantom block`/`stats`/`status` take effect or read live data instantly,
  without file-ownership conflicts.
- **File ownership.** Config you edit (`settings.json`, `blocklist_custom.txt`,
  `whitelist.txt`) stays user-owned. Runtime state the daemon writes
  (`blocklist.txt`, `stats.json`, `logs/`) is daemon-owned and read by the CLI
  over the socket.
- **LaunchDaemon, not LaunchAgent.** To run as root, Phantom installs to
  `/Library/LaunchDaemons/com.wilsonn.phantom.plist`. (A per-user LaunchAgent
  cannot run as root.) `KeepAlive` auto-restarts it within seconds of any crash,
  and the AdGuard direct fallback DNS keeps the internet alive if the proxy is
  ever unresponsive.

## Commands

| Command | Description |
| --- | --- |
| `phantom` | Quick status |
| `phantom install` / `uninstall` | First-time setup / full removal |
| `phantom start` / `stop` / `restart` | Manage the background service |
| `phantom status` | Detailed status |
| `phantom stats` | Blocked-ads dashboard (today / week / all-time) |
| `phantom logs [--days N]` | View recent log entries |
| `phantom test` | DNS diagnostics |
| `phantom block <domain>` / `unblock <domain>` | Custom blocklist |
| `phantom blocklist [--update]` | View custom list / force base-list update |
| `phantom set <profile>` | Switch DNS profile |
| `phantom profile save <name> --dns <ip>` / `use` / `list` | Manage profiles |
| `phantom config [set <key> <value>]` | View / change settings |
| `phantom export csv` / `json` | Export full stats history |
| `phantom version` | Show version |

## Config

Everything lives in `~/.phantom/`:

```
~/.phantom/
  settings.json          DNS profiles, upstream, preferences  (user-owned)
  blocklist.txt          Steven Black base list               (daemon-owned)
  blocklist_custom.txt   your custom blocks                   (user-owned)
  whitelist.txt          domains you've unblocked             (user-owned)
  stats.json             blocked counts + history             (daemon-owned)
  logs/                  daily logs, 30-day rolling window     (daemon-owned)
  phantom.sock           control socket                        (0600)
```

## Remote control (SSH)

Phantom has no remote-control feature of its own — and doesn't need one. SSH into
your Mac from your phone (e.g. with [Termius](https://termius.com)) over your
local network and run `phantom` commands directly:

```bash
ssh you@your-mac.local
phantom stats
```

Enable Remote Login in **System Settings → General → Sharing** first.

## Local development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .

# Run the proxy on a high port (no root needed) for testing:
PHANTOM_HOME=/tmp/phantom-dev python -c \
  "from phantom.storage import store; s=store.load_settings(); s['port']=5300; store.save_settings(s)"
PHANTOM_HOME=/tmp/phantom-dev phantom run
```

## Roadmap

- **v1.1** — scheduled DNS switching, schedule management
- **v1.2** — terminal theme toggle, self-update, per-domain history
- **v2.0** — Linux (`resolv.conf` / `systemd-resolved`, systemd service)
- **v3.0** — Windows (`netsh`, Task Scheduler), formal remote-control decisions

## License

MIT © Wilson Nshizirungu
