"""Phantom CLI — every ``phantom`` command (spec §5)."""

from __future__ import annotations

import os
import socket
import sys
import time

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .blocklist import manager as blocklist_manager
from .blocklist import updater as blocklist_updater
from .proxy import control
from .stats import tracker as stats
from .storage import store

console = Console()


# --- helpers --------------------------------------------------------------

def _ensure_root() -> None:
    """Re-exec the current command under sudo if not already root."""
    if os.geteuid() == 0:
        return
    if os.path.basename(sys.argv[0]).startswith("phantom"):
        cmd = ["sudo", *sys.argv]
    else:
        cmd = ["sudo", sys.executable, "-m", "phantom.main", *sys.argv[1:]]
    console.print("[dim]Requesting administrator privileges…[/dim]")
    os.execvp("sudo", cmd)  # replaces this process


def _reload_daemon() -> None:
    """Tell a running daemon to re-read config/blocklist. No-op if stopped."""
    try:
        control.send("reload")
    except ConnectionError:
        pass


def _fmt_uptime(seconds: int) -> str:
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def _live_status() -> dict | None:
    try:
        reply = control.send("status")
        return reply if reply.get("ok") else None
    except ConnectionError:
        return None


# --- root group -----------------------------------------------------------

@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Phantom — silent DNS manager. Blocks ads. Starts on login."""
    if ctx.invoked_subcommand is None:
        _quick_status()


def _quick_status() -> None:
    st = _live_status()
    if st:
        body = (
            f"[green]Status:[/green]   🟢 Active\n"
            f"DNS:      {st['upstream']} (127.0.0.1)\n"
            f"Network:  {st.get('network', 'unknown')}\n"
            f"Blocked:  {st['today']:,} today"
        )
    else:
        body = (
            "[red]Status:[/red]   ⚫ Not running\n"
            "Run [bold]phantom start[/bold] to launch the service."
        )
    console.print(Panel(body, title="👻 Phantom", expand=False))


# --- setup commands -------------------------------------------------------

def _wait_for_proxy(port: int, timeout: float = 10.0) -> bool:
    """Return True once the proxy answers a DNS query on 127.0.0.1:<port>."""
    from dnslib import DNSRecord
    deadline = time.time() + timeout
    query = DNSRecord.question("example.com", "A").pack()
    while time.time() < deadline:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(1.5)
                s.sendto(query, ("127.0.0.1", port))
                s.recvfrom(4096)
            return True
        except OSError:
            time.sleep(0.5)
    return False


@cli.command()
def install() -> None:
    """First-time setup: blocklist, LaunchDaemon, system DNS."""
    _ensure_root()
    from .dns import mac
    from .service import launchagent

    home = launchagent.user_phantom_home()
    os.environ["PHANTOM_HOME"] = str(home)
    store.ensure_dirs()

    console.print("→ Downloading Steven Black blocklist…")
    try:
        count = blocklist_updater.update(force=True)
        console.print(f"  [green]✓[/green] {count:,} domains")
    except Exception as exc:
        # Not fatal: with no blocklist the proxy just forwards everything,
        # so the internet still works — it simply won't block ads yet.
        console.print(f"  [yellow]![/yellow] blocklist download failed: {exc}")

    if not store.settings_path().exists():
        store.save_settings(store.load_settings())

    console.print("→ Registering Phantom as a login service…")
    launchagent.install()

    # GUARD: do not touch system DNS until the proxy is proven to answer on
    # port 53. If it never comes up, we abort with DNS completely untouched.
    port = int(store.get_setting("port", 53))
    console.print(f"→ Waiting for the proxy to answer on 127.0.0.1:{port}…")
    if not _wait_for_proxy(port):
        console.print("[red]✗ The proxy did not start. DNS left UNCHANGED.[/red]")
        console.print("  Check logs at "
                      f"{home / 'logs' / 'daemon.err.log'} then retry, or run "
                      "[bold]phantom uninstall[/bold] to remove the service.")
        sys.exit(1)
    console.print("  [green]✓[/green] proxy is answering")

    console.print("→ Setting DNS to 127.0.0.1 with AdGuard fallback…")
    mac.apply_phantom_dns()

    console.print("[green]✓ Phantom is running. It starts automatically on every "
                  "login.[/green]")


@cli.command()
@click.confirmation_option(prompt="Remove Phantom and reset DNS to defaults?")
def uninstall() -> None:
    """Full removal: stop service, reset DNS, delete ~/.phantom."""
    _ensure_root()
    import shutil

    from .dns import mac
    from .service import launchagent

    console.print("→ Stopping service and removing LaunchDaemon…")
    launchagent.uninstall()
    console.print("→ Resetting DNS to DHCP defaults…")
    try:
        mac.reset_dns()
    except Exception as exc:
        console.print(f"  [yellow]![/yellow] {exc}")
    home = launchagent.user_phantom_home()
    console.print(f"→ Deleting {home}…")
    shutil.rmtree(home, ignore_errors=True)
    console.print("[green]✓ Phantom fully removed.[/green]")


@cli.command()
def update() -> None:
    """Update Phantom itself to the latest version from PyPI."""
    import subprocess
    console.print("Updating phantom-dns from PyPI…")
    subprocess.run([sys.executable, "-m", "pip", "install", "-U", "phantom-dns"])


# --- service commands -----------------------------------------------------

@cli.command()
def start() -> None:
    """Start the Phantom background service."""
    _ensure_root()
    from .service import launchagent
    launchagent.start()
    console.print("[green]✓ Phantom started.[/green]")


@cli.command()
def stop() -> None:
    """Stop the Phantom background service."""
    _ensure_root()
    from .service import launchagent
    launchagent.stop()
    console.print("[yellow]Phantom stopped.[/yellow]")


@cli.command()
def restart() -> None:
    """Restart the service (useful after config changes)."""
    _ensure_root()
    from .service import launchagent
    launchagent.restart()
    console.print("[green]✓ Phantom restarted.[/green]")


# --- status & info --------------------------------------------------------

@cli.command()
def status() -> None:
    """Detailed service status."""
    st = _live_status()
    if not st:
        console.print(Panel("[red]Phantom is not running.[/red]",
                            title="👻 Phantom", expand=False))
        return
    last = st.get("blocklist_last_update")
    last_str = (f"{(time.time() - last) / 86400:.1f} days ago"
                if last else "never")
    table = Table(show_header=False, box=None)
    table.add_row("Status", "🟢 Active")
    table.add_row("Upstream DNS", str(st["upstream"]))
    table.add_row("Fallback", str(st.get("upstream_fallback")))
    table.add_row("Active profile", str(st.get("active_profile")))
    table.add_row("Network", st.get("network", "unknown"))
    table.add_row("Blocklist", f"{st.get('blocklist_count') or 0:,} domains")
    table.add_row("Last update", last_str)
    table.add_row("Uptime", _fmt_uptime(st.get("uptime", 0)))
    console.print(Panel(table, title="👻 Phantom — Status", expand=False))


@click.command(name="stats")
def stats_cmd() -> None:
    """Blocked-ads dashboard: today / this week / all-time."""
    st = _live_status() or stats.read_snapshot()
    net = st.get("network", "—")
    active = "🟢 Active" if _live_status() else "⚫ Stopped"
    body = (
        f"Today:       {st.get('today', 0):>7,} domains blocked\n"
        f"This week:   {st.get('week', 0):>7,} domains blocked\n"
        f"All-time:    {st.get('all_time', 0):>7,} domains blocked\n"
        f"────────────────────────────────\n"
        f"DNS:         {st.get('upstream', store.get_setting('upstream'))} "
        f"(127.0.0.1)\n"
        f"Network:     {net}\n"
        f"Status:      {active}"
    )
    if st.get("uptime"):
        body += f"\nUptime:      {_fmt_uptime(st['uptime'])}"
    console.print(Panel(body, title="🛡  Phantom — Blocked Stats", expand=False))


@cli.command()
@click.option("--days", default=30, help="How many days of logs to show.")
def logs(days: int) -> None:
    """View log entries from the last 30 days."""
    from .logs import logger
    lines = logger.read_recent(days)
    if not lines:
        console.print("[dim]No log entries yet.[/dim]")
        return
    for line in lines[-500:]:
        console.print(line)


@cli.command()
def test() -> None:
    """DNS diagnostics: upstream reachability, latency, ad blocking."""
    from dnslib import QTYPE, DNSRecord

    console.print("Testing Phantom DNS…")
    port = store.get_setting("port", 53)
    upstream = store.get_setting("upstream", store.DEFAULT_UPSTREAM)

    # 1. Local proxy reachable?
    running = control.is_running()
    console.print(f"  Local proxy (127.0.0.1:{port})   "
                  + ("[green]✓ reachable[/green]" if running
                     else "[red]✗ not running[/red]"))

    # 2. Upstream reachable + latency.
    try:
        q = DNSRecord.question("example.com", "A").pack()
        t0 = time.time()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(3)
            s.sendto(q, (upstream, 53))
            s.recvfrom(4096)
        ms = int((time.time() - t0) * 1000)
        console.print(f"  Upstream {upstream:<15} [green]✓ reachable ({ms}ms)[/green]")
    except OSError:
        console.print(f"  Upstream {upstream:<15} [red]✗ unreachable[/red]")

    # 3. Ad blocking active? Ask the proxy to resolve a known-blocked domain.
    if running:
        try:
            q = DNSRecord.question("doubleclick.net", "A").pack()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(3)
                s.sendto(q, ("127.0.0.1", port))
                data, _ = s.recvfrom(4096)
            ans = DNSRecord.parse(data)
            blocked = any(str(rr.rdata) == "0.0.0.0" for rr in ans.rr)
            console.print("  Ad blocking                  "
                          + ("[green]✓ active (→ 0.0.0.0)[/green]" if blocked
                             else "[yellow]! not blocking test domain[/yellow]"))
        except OSError:
            console.print("  Ad blocking                  [red]✗ no response[/red]")

    # 4. Blocklist loaded + last update.
    st = _live_status()
    if st:
        console.print(f"  Blocklist                    "
                      f"[green]✓ loaded ({st.get('blocklist_count') or 0:,} "
                      f"domains)[/green]")
    last = blocklist_updater.last_update()
    if last:
        console.print(f"  Last blocklist update        "
                      f"{(time.time() - last) / 86400:.1f} days ago")


@cli.command()
def version() -> None:
    """Show the installed Phantom version."""
    console.print(f"phantom {__version__}")


# --- DNS & profile commands -----------------------------------------------

@cli.command(name="set")
@click.argument("profile")
def set_profile(profile: str) -> None:
    """Switch to a saved DNS profile by name."""
    _use_profile(profile)


@cli.group()
def profile() -> None:
    """Manage saved DNS profiles."""


@profile.command("save")
@click.argument("name")
@click.option("--dns", required=True, help="Upstream DNS address for this profile.")
def profile_save(name: str, dns: str) -> None:
    store.save_profile(name, dns)
    console.print(f"[green]✓[/green] Saved profile '{name}' → {dns}")


@profile.command("use")
@click.argument("name")
def profile_use(name: str) -> None:
    _use_profile(name)


@profile.command("list")
def profile_list() -> None:
    profiles = store.list_profiles()
    active = store.active_profile()
    console.print("Active Profiles:")
    for name, cfg in profiles.items():
        marker = "[*]" if name == active else "[ ]"
        suffix = "  (active)" if name == active else ""
        console.print(f"  {marker} {name:<10} {cfg['dns']}{suffix}")


def _use_profile(name: str) -> None:
    try:
        cfg = store.use_profile(name)
    except KeyError:
        console.print(f"[red]No such profile: {name}[/red]")
        sys.exit(1)
    _reload_daemon()
    console.print(f"[green]✓[/green] Active profile → {name} ({cfg['dns']})")


# --- blocklist commands ---------------------------------------------------

@cli.command()
@click.argument("domain")
def block(domain: str) -> None:
    """Add a domain to your custom blocklist (blocked immediately)."""
    try:
        added = blocklist_manager.add_custom(domain)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)
    _reload_daemon()
    msg = "blocked" if added else "already blocked"
    console.print(f"[green]✓[/green] {domain} {msg}")


@cli.command()
@click.argument("domain")
def unblock(domain: str) -> None:
    """Remove a domain from your custom blocklist (or whitelist it)."""
    try:
        removed = blocklist_manager.remove_custom(domain)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)
    _reload_daemon()
    if removed:
        console.print(f"[green]✓[/green] {domain} unblocked")
    else:
        console.print(f"[green]✓[/green] {domain} whitelisted (was in base list)")


@cli.command()
@click.option("--update", "do_update", is_flag=True,
              help="Force an immediate Steven Black list update.")
def blocklist(do_update: bool) -> None:
    """View your custom blocklist, or force a base-list update."""
    if do_update:
        try:
            reply = control.send("update_blocklist", force=True, timeout=60)
            if reply.get("ok"):
                console.print(f"[green]✓[/green] Updated — "
                              f"{reply['count']:,} domains")
            else:
                console.print(f"[red]Update failed: {reply.get('error')}[/red]")
        except ConnectionError:
            count = blocklist_updater.update(force=True)
            console.print(f"[green]✓[/green] Updated — {count:,} domains")
        return
    items = blocklist_manager.list_custom()
    if not items:
        console.print("[dim]Your custom blocklist is empty.[/dim]")
        return
    for d in items:
        console.print(d)


# --- config commands ------------------------------------------------------

@cli.group(invoke_without_command=True)
@click.pass_context
def config(ctx: click.Context) -> None:
    """View or change settings."""
    if ctx.invoked_subcommand is None:
        settings = store.load_settings()
        table = Table(title="Phantom Settings")
        table.add_column("Setting")
        table.add_column("Value")
        for key in ("upstream", "upstream_fallback", "notify",
                    "active_profile", "port"):
            table.add_row(key, str(settings.get(key)))
        console.print(table)


@config.command("set")
@click.argument("key")
@click.argument("value")
def config_set(key: str, value: str) -> None:
    """Change a setting, e.g. 'config set upstream 1.1.1.1'."""
    if key == "notify":
        parsed = value.lower() in ("true", "1", "yes", "on")
    elif key == "port":
        parsed = int(value)
    else:
        parsed = value
    store.set_setting(key, parsed)
    _reload_daemon()
    console.print(f"[green]✓[/green] {key} = {parsed}")


# --- export commands ------------------------------------------------------

@cli.command(name="export")
@click.argument("fmt", type=click.Choice(["csv", "json"]))
def export_cmd(fmt: str) -> None:
    """Export full stats history to stats.csv / stats.json."""
    dest = f"stats.{fmt}"
    if fmt == "csv":
        stats.export_csv(dest)
    else:
        stats.export_json(dest)
    console.print(f"[green]✓[/green] Exported → {os.path.abspath(dest)}")


# --- daemon entry points --------------------------------------------------

@cli.command(hidden=True)
def run() -> None:
    """Run the DNS proxy in the foreground (invoked by the LaunchDaemon)."""
    from .proxy import server
    server.run()


@cli.command()
def watch() -> None:
    """Watch for network changes and reapply DNS (foreground)."""
    from .dns import mac
    from .utils import network
    console.print("Watching for network changes… (Ctrl-C to stop)")

    def on_change() -> None:
        mac.apply_phantom_dns()
        console.print(f"  DNS reapplied → {network.describe_network()}")

    try:
        network.watch(on_change)
    except KeyboardInterrupt:
        console.print("Stopped.")


# Registered separately: the function name would otherwise clash with the
# imported ``stats`` module.
cli.add_command(stats_cmd)


if __name__ == "__main__":
    cli()
