#!/usr/bin/env python3
"""Stack container health watch: tray + desktop notifications.

Polls Docker for per-container state and healthcheck status, notifies on
transitions only (a container turns unhealthy or stopped, the Docker daemon
disappears, or a problem recovers), and keeps a tray icon that opens the
Stacks GUI on click.

Host defaults: /etc/ncc/stack-health-watch.json
This user:     ~/.config/ncc/stack-health-watch.json

The tray stack menu can be narrowed with the ``show`` setting (all /
running / problems); notifications always cover every transition.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

DEFAULTS: dict = {
    "enable": True,
    "interval": "5m",
    "notify": True,
    "tray": True,
    "hosts": [],
    "show": "all",
}

_INTERVAL_RE = re.compile(r"^(\d+)\s*(s|m|h)$")
# Severities that page the user; "starting" is transient and stays quiet.
_PROBLEM = ("down", "unhealthy")
# Remote hosts are polled over non-interactive SSH (keys/known_hosts must exist).
_SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
_INSPECT_FMT = (
    "{{.Name}}\t{{.State.Status}}\t"
    "{{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}}\t{{.RestartCount}}\t"
    "{{json .Config.Labels}}\t{{.State.ExitCode}}\t{{json .NetworkSettings.Ports}}"
)
_ICON_COLORS = {
    "ok": "#3DDC97",
    "starting": "#E6A23C",
    "unhealthy": "#E06C75",
    "down": "#E06C75",
    "daemon-down": "#E06C75",
    "empty": "#8B93A7",
    "error": "#E06C75",
}
_TRAY_TICK_SECONDS = 30.0


def log(msg: str) -> None:
    print(f"ncc-stacks-health-watch: {msg}", file=sys.stderr, flush=True)


def parse_interval(spec: str, default: int = 300) -> int:
    """Parse ``30s`` / ``5m`` / ``1h`` into seconds; anything else → default."""
    match = _INTERVAL_RE.fullmatch((spec or "").strip().lower())
    if match is None:
        return default
    factors = {"s": 1, "m": 60, "h": 3600}
    seconds = int(match.group(1)) * factors[match.group(2)]
    return seconds if seconds > 0 else default


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    etc = Path(os.environ.get("NCC_STACK_HEALTH_CONFIG", "/etc/ncc/stack-health-watch.json"))
    user = Path.home() / ".config" / "ncc" / "stack-health-watch.json"
    for src in (_read_json(etc), _read_json(user)):
        for key, value in src.items():
            if key in DEFAULTS and value is not None:
                cfg[key] = value
    return cfg


def cache_dir() -> Path:
    path = Path.home() / ".cache" / "ncc"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _normalize_state(state: dict) -> dict:
    """v1 states were flat (fingerprints/daemonUp at top level); they describe
    the local host. v2 stores one entry per host under ``hosts``."""
    if not state:
        return {"hosts": {}}
    if isinstance(state.get("hosts"), dict):
        return state
    return {"hosts": {"local": state}}


def load_state() -> dict:
    return _normalize_state(_read_json(cache_dir() / "stack-health-state.json"))


def save_state(state: dict) -> None:
    path = cache_dir() / "stack-health-state.json"
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def acquire_lock():
    handle = open(cache_dir() / "stack-health.lock", "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        log("already running")
        return None
    return handle


def _parse_inspect_lines(stdout: str) -> list:
    containers = []
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        restarts = parts[3]
        entry = {
            "name": parts[0].lstrip("/"),
            "state": parts[1],
            "health": parts[2],
            "restarts": int(restarts) if restarts.isdigit() else 0,
        }
        if len(parts) >= 5:
            entry.update(_stack_labels(parts[4]))
        if len(parts) >= 6:
            try:
                entry["exitcode"] = int(parts[5])
            except ValueError:
                pass
        if len(parts) >= 7:
            entry["ports"] = _parse_ports(parts[6])
        containers.append(entry)
    return containers


_TRAEFIK_RULE_RE = re.compile(r"Host\(`([^`]+)`\)")
_STACK_FALLBACK = "(no stack)"


def _stack_labels(blob: str) -> dict:
    """Compose project + Traefik domains from a container's label JSON."""
    try:
        labels = json.loads(blob)
    except (TypeError, ValueError):
        return {}
    if not isinstance(labels, dict):
        return {}
    out: dict = {}
    project = labels.get("com.docker.compose.project")
    if project:
        out["project"] = str(project)
    if str(labels.get("com.ncc.health.oneoff", "")).strip().lower() in ("1", "true", "yes"):
        out["oneoff"] = True
    domains = set()
    for key, value in labels.items():
        if key.startswith("traefik.http.routers.") and key.endswith(".rule"):
            domains.update(_TRAEFIK_RULE_RE.findall(str(value)))
    if domains:
        out["domains"] = sorted(domains)
    return out


def _stack_of(container: dict) -> str:
    return str(container.get("project") or _STACK_FALLBACK)


def _parse_ports(blob: str) -> list:
    """Published port bindings → ``[{"host_ip", "host_port", "container_port", "proto"}]``."""
    try:
        raw = json.loads(blob)
    except (TypeError, ValueError):
        return []
    if not isinstance(raw, dict):
        return []
    out: list = []
    for container_side, bindings in raw.items():
        cport, _, proto = str(container_side).partition("/")
        if not isinstance(bindings, list):
            continue
        for binding in bindings:
            if not isinstance(binding, dict):
                continue
            out.append(
                {
                    "host_ip": str(binding.get("HostIp") or ""),
                    "host_port": str(binding.get("HostPort") or ""),
                    "container_port": cport or proto,
                    "proto": proto or "tcp",
                }
            )
    return out


def _port_label(port: dict) -> str:
    """Readable published-port label: localhost:8080, 192.168.1.5:8080, or 8080."""
    ip = str(port.get("host_ip") or "")
    host = str(port.get("host_port") or "?")
    if ip in ("127.0.0.1", "::1"):
        return f"localhost:{host}"
    if ip in ("", "0.0.0.0"):
        return host
    return f"{ip}:{host}"


def stack_groups(report: dict, prev_host) -> list:
    """One row per compose stack of a host's report, problem stacks first.

    Row: ``{name, domains, ports, total, running, finished, bad: [container, ...]}``.
    """
    if not report.get("daemon"):
        return []
    problems = {c["name"] for c in problem_containers(report, prev_host)}
    groups: dict = {}
    for c in report.get("containers") or []:
        key = _stack_of(c)
        g = groups.setdefault(
            key,
            {
                "name": key,
                "domains": set(),
                "ports": set(),
                "total": 0,
                "running": 0,
                "finished": 0,
                "bad": [],
            },
        )
        g["total"] += 1
        if str(c.get("state")) == "running":
            g["running"] += 1
        elif classify(c) == "finished":
            g["finished"] += 1
        for d in c.get("domains") or []:
            g["domains"].add(str(d))
        for p in c.get("ports") or []:
            label = _port_label(p)
            if label:
                g["ports"].add(label)
        if c["name"] in problems:
            g["bad"].append(c)
    rows = []
    for g in groups.values():
        g["domains"] = sorted(g["domains"])
        g["ports"] = sorted(g["ports"])
        g["bad"].sort(key=lambda c: str(c.get("name")))
        rows.append(g)
    rows.sort(key=lambda g: (not g["bad"], g["name"]))
    return rows


def stack_line(group: dict) -> str:
    """Tray-menu line: marker, stack name, reachability, verdict.

    Reachability = the stack's Traefik domains; a stack without domains
    carries its published ports (max two, then ``+n``) instead.
    """
    reach = list(group["domains"])
    if not reach:
        ports = list(group.get("ports") or [])
        reach = ports[:2]
        if len(ports) > 2:
            reach.append(f"+{len(ports) - 2}")
    where = f" — {', '.join(reach)}" if reach else ""
    if group["bad"]:
        detail = []
        for c in group["bad"][:3]:
            state = str(c.get("state"))
            tag = "unhealthy" if state == "running" else state
            detail.append(f"{c.get('name')} ({tag})")
        if len(group["bad"]) > 3:
            detail.append(f"(+{len(group['bad']) - 3})")
        return (
            f"✗ {group['name']}{where} — {len(group['bad'])}/{group['total']} "
            f"unhealthy: {', '.join(detail)}"
        )
    if group["running"] > 0:
        return f"✓ {group['name']}{where} — healthy ({group['running']}/{group['total']})"
    if group.get("finished") and group["finished"] == group["total"]:
        return f"○ {group['name']}{where} — finished ({group['total']})"
    return f"○ {group['name']}{where} — stopped ({group['total']})"


def _show_rows(rows: list, mode: str) -> list:
    """Apply the tray ``show`` preference (all / running / problems)."""
    if mode == "running":
        return [g for g in rows if g["running"] > 0]
    if mode == "problems":
        return [g for g in rows if g["bad"]]
    return rows


def collect_containers() -> dict:
    """Snapshot of all local containers: ``{containers, daemon, error}``.

    ``containers`` entries carry name, state, healthcheck status (``-`` when
    the image defines none), restart count, exit code, and the one-shot
    declaration (``oneoff``) when the container carries the
    ``com.ncc.health.oneoff`` label.
    """
    try:
        proc = subprocess.run(
            ["docker", "ps", "-aq"], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"containers": [], "daemon": False, "error": str(exc)}
    if proc.returncode != 0:
        detail = (proc.stderr or "docker ps failed").strip()
        return {"containers": [], "daemon": False, "error": detail[:200]}
    ids = proc.stdout.split()
    if not ids:
        return {"containers": [], "daemon": True, "error": None}
    try:
        proc = subprocess.run(
            ["docker", "inspect", "--format", _INSPECT_FMT, *ids],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"containers": [], "daemon": True, "error": str(exc)}
    if proc.returncode != 0:
        detail = (proc.stderr or "docker inspect failed").strip()
        return {"containers": [], "daemon": True, "error": detail[:200]}
    return {"containers": _parse_inspect_lines(proc.stdout), "daemon": True, "error": None}


def _host_label(host: str) -> str:
    """Short display label for a watch target (local stays unlabeled)."""
    return "" if host == "local" else str(host).split("@")[-1]


def _ssh_run(host: str, argv: list) -> subprocess.CompletedProcess:
    remote = " ".join(shlex.quote(a) for a in argv)
    return subprocess.run(
        ["ssh", *_SSH_OPTS, host, remote],
        capture_output=True, text=True, timeout=45,
    )


def collect_containers_remote(host: str) -> dict:
    """Same snapshot shape as :func:`collect_containers`, over non-interactive SSH."""
    try:
        proc = _ssh_run(host, ["docker", "ps", "-aq"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"containers": [], "daemon": False, "error": f"ssh {host}: {exc}"}
    if proc.returncode == 255:
        detail = (proc.stderr or f"ssh {host} failed").strip()
        return {"containers": [], "daemon": False, "error": detail[:200]}
    if proc.returncode != 0:
        detail = (proc.stderr or "docker ps failed").strip()
        return {"containers": [], "daemon": False, "error": detail[:200]}
    ids = proc.stdout.split()
    if not ids:
        return {"containers": [], "daemon": True, "error": None}
    try:
        proc = _ssh_run(host, ["docker", "inspect", "--format", _INSPECT_FMT, *ids])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"containers": [], "daemon": True, "error": f"ssh {host}: {exc}"}
    if proc.returncode != 0:
        detail = (proc.stderr or "docker inspect failed").strip()
        return {"containers": [], "daemon": True, "error": detail[:200]}
    return {"containers": _parse_inspect_lines(proc.stdout), "daemon": True, "error": None}


def collect_reports(cfg: dict) -> dict:
    """Per-host snapshots: ``{"local": report, "<ssh target>": report, ...}``."""
    reports = {"local": collect_containers()}
    for host in cfg.get("hosts") or []:
        reports[str(host)] = collect_containers_remote(str(host))
    return reports


def classify(container: dict) -> str:
    """Per-container severity: ok | starting | unhealthy | down | finished.

    ``finished`` is reserved for containers that declared themselves a
    one-shot job (``com.ncc.health.oneoff``) and exited with code 0 — a
    successful completion, not a problem. Everything else that is not
    running stays ``down``.
    """
    state = str(container.get("state") or "")
    health = str(container.get("health") or "-")
    if state == "running":
        if health == "unhealthy":
            return "unhealthy"
        if health == "starting":
            return "starting"
        return "ok"
    if state == "exited" and container.get("oneoff") and container.get("exitcode") == 0:
        return "finished"
    return "down"


def _severity_from_fingerprint(fp: str) -> str:
    state, _, health = str(fp).partition("|")
    return classify({"state": state, "health": health})


def _fingerprint(container: dict) -> str:
    return f"{container.get('state')}|{container.get('health')}"


def _was_running(fp: str | None) -> bool:
    return str(fp or "").partition("|")[0] == "running"


def benign_stopped(container: dict, prev_fp: str | None) -> bool:
    """A container that was already non-running at baseline and stays in the
    same state is normal (one-shot jobs, stopped devcontainers, leftovers
    that were never started) — not a problem.
    """
    return (
        container.get("state") in ("exited", "created")
        and prev_fp is not None
        and prev_fp == _fingerprint(container)
    )


def problem_containers(report: dict, prev_state: dict | None = None) -> list:
    """Containers that count as a problem for tray and status text."""
    containers = report.get("containers") or []
    prev_fp = (prev_state or {}).get("fingerprints") or {}
    has_history = prev_state is not None
    problems = []
    for c in containers:
        severity = classify(c)
        if severity not in _PROBLEM:
            continue
        if severity == "down" and has_history:
            if benign_stopped(c, prev_fp.get(c.get("name"))):
                continue
        problems.append(c)
    return problems


def overall_status(report: dict, prev_state: dict | None = None) -> str:
    if not report.get("daemon"):
        return "error" if report.get("error") else "daemon-down"
    containers = report.get("containers") or []
    if not containers:
        return "empty"
    problems = problem_containers(report, prev_state)
    if not problems:
        severities = [classify(c) for c in containers]
        return "starting" if "starting" in severities else "ok"
    states = {classify(c) for c in problems}
    if "down" in states:
        return "down"
    return "unhealthy"


def diff_transitions(prev_state: dict | None, report: dict) -> dict:
    """Pure transition diff against the previous snapshot.

    ``prev_state is None`` (first run) only records a baseline: nothing is
    notified, so a watcher start never pages the user for the existing state.
    """
    result = {
        "newly_problem": [],
        "newly_finished": [],
        "recovered": [],
        "daemon_lost": False,
        "daemon_returned": False,
        "first_run": prev_state is None,
    }
    if prev_state is None:
        return result
    containers = report.get("containers") or []
    daemon_up = bool(report.get("daemon"))
    prev_daemon = bool(prev_state.get("daemonUp", True))
    if daemon_up and not prev_daemon:
        result["daemon_returned"] = True
    if prev_daemon and not daemon_up:
        result["daemon_lost"] = True
    if not daemon_up:
        return result
    prev_fp = prev_state.get("fingerprints") or {}
    for c in containers:
        fp = _fingerprint(c)
        severity = classify(c)
        old = prev_fp.get(c.get("name"))
        if severity == "unhealthy":
            # A healthcheck verdict only exists while running — always page.
            if old != fp:
                result["newly_problem"].append(c)
        elif severity == "down":
            # Page only for containers that were running before. One-shot
            # jobs and never-started containers record silently, so a
            # watcher never pages for containers that exit by design.
            if old is not None and _was_running(old) and old != fp:
                result["newly_problem"].append(c)
        elif severity == "finished":
            # Info only: a declared one-shot job ended successfully. Announce
            # the transition once; a finished container that lingers stays quiet.
            if old is None or old != fp:
                result["newly_finished"].append(c)
        elif severity == "ok" and old is not None:
            if _severity_from_fingerprint(old) in _PROBLEM:
                result["recovered"].append(c)
    return result


def status_text(status: str, report: dict, prev_state: dict | None = None) -> str:
    containers = report.get("containers") or []
    total = len(containers)
    if status == "ok":
        return f"Stacks healthy ({total} containers)"
    if status == "starting":
        return f"Stacks starting ({total} containers)"
    if status == "empty":
        return "No containers found"
    if status == "daemon-down":
        return "Docker daemon not running"
    if status == "error":
        return f"Health check failed: {report.get('error') or 'unknown'}"
    bad = problem_containers(report, prev_state)
    names = ", ".join(str(c.get("name")) for c in bad)
    return f"{len(bad)}/{total} containers unhealthy or stopped: {names}"


def fleet_status_text(reports: dict, prev_hosts: dict | None = None) -> str:
    """Per-host status lines joined; remote hosts carry their label."""
    prev_hosts = prev_hosts or {}
    parts = []
    for host, report in reports.items():
        prev_host = prev_hosts.get(host)
        if prev_host is None and report.get("daemon"):
            total = len(report.get("containers") or [])
            text = f"Recording baseline ({total} containers)"
        else:
            text = status_text(overall_status(report, prev_host), report, prev_host)
        label = _host_label(host)
        parts.append(text if not label else f"{label}: {text}")
    return " | ".join(parts)


def notify(title: str, body: str, urgency: str = "normal") -> None:
    binary = os.environ.get("NCC_NOTIFY_SEND") or shutil.which("notify-send")
    if not binary:
        log(f"{title}: {body}")
        return
    subprocess.run(
        [binary, "-a", "NCC", "-u", urgency, title, body], check=False
    )


def _host_prefix(container: dict) -> str:
    host = container.get("host")
    if not host or host == "local":
        return ""
    return f"[{_host_label(host)}] "


def _problem_line(container: dict) -> str:
    """One clearly recognizable line per stack: marker, host, name, verdict."""
    prefix = _host_prefix(container)
    name = str(container.get("name"))
    if classify(container) == "unhealthy":
        return f"✗ {prefix}{name} — UNHEALTHY (healthcheck)"
    state = str(container.get("state") or "?")
    restarts = int(container.get("restarts") or 0)
    if state == "restarting":
        return f"✗ {prefix}{name} — RESTARTING ({restarts} restarts)"
    if state == "created":
        return f"✗ {prefix}{name} — NEVER STARTED (created)"
    if container.get("oneoff"):
        code = container.get("exitcode")
        return f"✗ {prefix}{name} — JOB FAILED (exit {code if code is not None else '?'})"
    exitcode = container.get("exitcode")
    suffix = f", exit {exitcode}" if exitcode not in (None, 0) else ""
    return f"✗ {prefix}{name} — STOPPED ({state}{suffix})"


def _recovered_line(container: dict) -> str:
    return f"✓ {_host_prefix(container)}{container.get('name')} — healthy again"


def _finished_line(container: dict) -> str:
    code = container.get("exitcode")
    suffix = f" (exit {code})" if code is not None else ""
    return f"✓ {_host_prefix(container)}{container.get('name')} — finished{suffix}"


def notify_transitions(cfg: dict, result: dict) -> None:
    if not cfg.get("notify", True):
        return
    if result["daemon_lost"]:
        notify("Stack watch", "Docker daemon is not running", "critical")
    if result["daemon_returned"]:
        notify("Stack watch", "Docker daemon is back", "normal")
    problems = result["newly_problem"]
    if problems:
        # One stack per line — a comma-joined blob is unreadable in a popup.
        body = "\n".join(_problem_line(c) for c in problems)
        notify(f"Stack unhealthy ({len(problems)})", body, "critical")
    recovered = result["recovered"]
    if recovered:
        body = "\n".join(_recovered_line(c) for c in recovered)
        notify(f"Stack recovered ({len(recovered)})", body, "normal")
    finished = result.get("newly_finished") or []
    if finished:
        body = "\n".join(_finished_line(c) for c in finished)
        notify(f"Stack job finished ({len(finished)})", body, "normal")


def save_snapshot(reports: dict, status: str) -> None:
    state = {
        "hosts": {
            host: {
                "fingerprints": {
                    str(c.get("name")): _fingerprint(c)
                    for c in report.get("containers") or []
                },
                "daemonUp": bool(report.get("daemon")),
            }
            for host, report in reports.items()
        },
        "checkedAt": datetime.now().replace(microsecond=0).isoformat(),
        "status": status,
    }
    save_state(state)


_STATUS_RANK = {
    "ok": 0,
    "empty": 0,
    "starting": 1,
    "unhealthy": 2,
    "down": 3,
    "daemon-down": 4,
    "error": 5,
}


def aggregate_status(statuses: dict) -> str:
    """Worst per-host status wins for the shared tray icon."""
    worst = "ok"
    for status in statuses.values():
        if _STATUS_RANK.get(status, 0) > _STATUS_RANK.get(worst, 0):
            worst = status
    return worst


def handle_report(cfg: dict, reports: dict) -> str:
    prev = load_state().get("hosts") or {}
    result = {
        "newly_problem": [],
        "newly_finished": [],
        "recovered": [],
        "daemon_lost": False,
        "daemon_returned": False,
        "first_run": True,
    }
    statuses = {}
    for host, report in reports.items():
        prev_host = prev.get(host)
        diff = diff_transitions(prev_host, report)
        if not diff["first_run"]:
            result["first_run"] = False
        for container in diff["newly_problem"]:
            result["newly_problem"].append({**container, "host": host})
        for container in diff["newly_finished"]:
            result["newly_finished"].append({**container, "host": host})
        for container in diff["recovered"]:
            result["recovered"].append({**container, "host": host})
        result["daemon_lost"] = result["daemon_lost"] or diff["daemon_lost"]
        result["daemon_returned"] = result["daemon_returned"] or diff["daemon_returned"]
        if prev_host is None and report.get("daemon"):
            # No baseline yet: this poll records one. Settling, not a verdict
            # — daemon reachability still counts either way.
            statuses[host] = "starting"
        else:
            statuses[host] = overall_status(report, prev_host)
    status = aggregate_status(statuses)
    log(fleet_status_text(reports, prev))
    notify_transitions(cfg, result)
    save_snapshot(reports, status)
    return status


def run_check(cfg: dict) -> dict:
    return collect_reports(cfg)


def open_stacks_gui() -> None:
    binary = shutil.which("ncc")
    if binary is None:
        notify("Stacks GUI", "ncc not found in PATH", "normal")
        return
    try:
        subprocess.Popen(
            [binary, "stacks", "--gui"], start_new_session=True
        )
    except OSError as exc:
        notify("Stacks GUI", f"Could not start the GUI: {exc}", "normal")


_X11_DIR = "/tmp/.X11-unix"
_X11_NAME = re.compile(r"^X(\d+)$")


def choose_display(
    session: str, wayland_name: str | None, x11_display: str | None
) -> tuple[str, str] | None:
    """Pick the display variable for this session.

    ``XDG_SESSION_TYPE=x11`` with an X socket selects ``DISPLAY``.
    A Wayland socket selects ``WAYLAND_DISPLAY`` in every other case, including
    when XWayland also created an X socket. X11 is used when it is the only socket.
    """
    if (session or "").strip().lower() == "x11" and x11_display:
        return ("DISPLAY", x11_display)
    if wayland_name:
        return ("WAYLAND_DISPLAY", wayland_name)
    if x11_display:
        return ("DISPLAY", x11_display)
    return None


def _newest_owned_socket(directory: str, accept) -> str | None:
    """Return the accepted name of the newest socket in ``directory`` owned by this user."""
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    newest: tuple[float, str] | None = None
    uid = os.getuid()
    for name in names:
        chosen = accept(name)
        if not chosen:
            continue
        path = os.path.join(directory, name)
        try:
            st = os.stat(path, follow_symlinks=False)
        except OSError:
            continue
        if st.st_uid != uid or not stat.S_ISSOCK(st.st_mode):
            continue
        if newest is None or st.st_mtime >= newest[0]:
            newest = (st.st_mtime, chosen)
    return None if newest is None else newest[1]


def _wayland_socket_name(name: str) -> str | None:
    if name.startswith("wayland-") and not name.endswith(".lock"):
        return name
    return None


def _x11_display_name(name: str) -> str | None:
    match = _X11_NAME.fullmatch(name)
    if match is None:
        return None
    return f":{match.group(1)}"


def _adopt_xauthority() -> None:
    """Point XAUTHORITY at this user's cookie when the session did not export it."""
    if os.environ.get("XAUTHORITY"):
        return
    runtime = os.environ.get("XDG_RUNTIME_DIR") or ""
    newest: tuple[float, str] | None = None
    if runtime:
        try:
            names = os.listdir(runtime)
        except OSError:
            names = []
        uid = os.getuid()
        for name in names:
            if name != ".Xauthority" and not name.startswith("xauth"):
                continue
            path = os.path.join(runtime, name)
            try:
                st = os.stat(path, follow_symlinks=False)
            except OSError:
                continue
            if st.st_uid != uid or not stat.S_ISREG(st.st_mode):
                continue
            if newest is None or st.st_mtime >= newest[0]:
                newest = (st.st_mtime, path)
    if newest is not None:
        os.environ["XAUTHORITY"] = newest[1]
        return
    home_auth = os.path.join(os.path.expanduser("~"), ".Xauthority")
    try:
        st = os.stat(home_auth, follow_symlinks=False)
    except OSError:
        return
    if st.st_uid == os.getuid() and stat.S_ISREG(st.st_mode):
        os.environ["XAUTHORITY"] = home_auth


def _adopt_display_from_runtime() -> bool:
    """Set WAYLAND_DISPLAY or DISPLAY from the socket when neither variable is set.

    A user service receives neither variable from the compositor.
    Wayland uses the newest ``wayland-N`` socket in ``$XDG_RUNTIME_DIR``.
    X11 uses the newest ``X<N>`` socket in ``/tmp/.X11-unix`` as ``DISPLAY=:<N>``.
    """
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return True
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    os.environ.setdefault("XDG_RUNTIME_DIR", runtime)
    picked = choose_display(
        os.environ.get("XDG_SESSION_TYPE") or "",
        _newest_owned_socket(runtime, _wayland_socket_name),
        _newest_owned_socket(_X11_DIR, _x11_display_name),
    )
    if picked is None:
        return False
    key, value = picked
    os.environ[key] = value
    if key == "DISPLAY":
        _adopt_xauthority()
    return True


def wait_for_display(seconds: float = 20) -> bool:
    if _adopt_display_from_runtime():
        return True
    if not os.environ.get("XDG_CURRENT_DESKTOP") and not os.environ.get(
        "XDG_SESSION_TYPE"
    ):
        # No session variables: stop waiting after 20 seconds.
        seconds = min(seconds, 20)
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _adopt_display_from_runtime():
            return True
        time.sleep(1)
    return _adopt_display_from_runtime()


def _icon(status: str):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

    color = QColor(_ICON_COLORS.get(status, "#8B93A7"))
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(8, 8, 48, 48)
    painter.end()
    return QIcon(pixmap)


def run_tray(cfg: dict) -> int:
    from PySide6.QtCore import QObject, QTimer, Signal
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("ncc-stacks-health-watch")
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log("no system tray; background checks only")
        return run_headless(cfg)

    class Bridge(QObject):
        ready = Signal(object)

    bridge = Bridge()
    tray = QSystemTrayIcon(_icon("empty"))
    tray.setToolTip("Stacks health")
    menu = QMenu()
    status_action = menu.addAction("Stacks health")
    status_action.setEnabled(False)
    menu.addSeparator()
    gui_action = menu.addAction("Open Stacks GUI")
    refresh_action = menu.addAction("Refresh now")
    unhealthy_action = menu.addAction("Show unhealthy")
    menu.addSeparator()
    quit_action = menu.addAction("Quit")
    tray.setContextMenu(menu)

    state: dict = {"report": {}, "busy": False, "last_check": 0.0}
    row_actions: list = []

    def rebuild_stack_rows(reports: dict, prev: dict) -> None:
        """Menu body between the separators: per-host stack lines."""
        for action in row_actions:
            menu.removeAction(action)
            action.deleteLater()
        row_actions.clear()
        local_title = os.uname().nodename
        for host, report in (reports or {}).items():
            total = len(report.get("containers") or [])
            title = local_title if host == "local" else _host_label(host)
            prev_host = prev.get(host)
            rows = []
            if not report.get("daemon"):
                rows.append(f"  ✗ unreachable — {str(report.get('error') or '')[:60]}")
            elif prev_host is None:
                rows.append(f"  Recording baseline ({total} containers)")
            else:
                shown = _show_rows(
                    stack_groups(report, prev_host),
                    str(load_config().get("show") or "all"),
                )
                rows.extend(f"  {stack_line(g)}" for g in shown)
            header = QAction(f"{title} ({total} containers)", menu)
            header.setEnabled(False)
            menu.insertAction(gui_action, header)
            row_actions.append(header)
            for text in rows:
                action = QAction(text, menu)
                action.setEnabled(False)
                menu.insertAction(gui_action, action)
                row_actions.append(action)
    timer = QTimer()
    timer.setInterval(int(_TRAY_TICK_SECONDS * 1000))

    def apply_report(report: object) -> None:
        state["busy"] = False
        if not isinstance(report, dict):
            return
        state["report"] = report
        state["last_check"] = time.time()
        prev = load_state().get("hosts") or {}
        status = handle_report(load_config(), report)
        text = fleet_status_text(report, prev)
        tray.setIcon(_icon(status))
        tray.setToolTip(text[:200])
        status_action.setText(text[:80])
        rebuild_stack_rows(report, prev)
        tray.show()

    bridge.ready.connect(apply_report)

    def check_async() -> None:
        if state["busy"]:
            return
        state["busy"] = True

        def work() -> None:
            bridge.ready.emit(run_check(load_config()))

        threading.Thread(target=work, daemon=True).start()

    def on_tick() -> None:
        current = load_config()
        if not current.get("enable", True):
            app.quit()
            return
        due_seconds = parse_interval(str(current.get("interval") or "5m"))
        if time.time() - state["last_check"] >= due_seconds:
            check_async()

    timer.timeout.connect(on_tick)
    gui_action.triggered.connect(open_stacks_gui)
    refresh_action.triggered.connect(check_async)

    def show_unhealthy() -> None:
        reports = state["report"] or {}
        prev = load_state().get("hosts") or {}
        bad = []
        for host, report in reports.items():
            for container in problem_containers(report, prev.get(host)):
                bad.append({**container, "host": host})
        if not bad:
            notify("Stack watch", fleet_status_text(reports, prev), "normal")
            return
        detail = "\n".join(_problem_line(c) for c in bad)
        notify(f"Stack unhealthy ({len(bad)})", detail, "critical")

    unhealthy_action.triggered.connect(show_unhealthy)
    quit_action.triggered.connect(app.quit)
    # A click opens the Stacks GUI; the context menu stays on right-click.
    tray.activated.connect(
        lambda reason: open_stacks_gui()
        if reason == QSystemTrayIcon.ActivationReason.Trigger
        else None
    )
    QTimer.singleShot(1500, check_async)
    timer.start()
    return app.exec()


def run_headless(cfg: dict) -> int:
    handle_report(cfg, run_check(cfg))
    while True:
        current = load_config()
        if not current.get("enable", True):
            return 0
        due_seconds = parse_interval(str(current.get("interval") or "5m"))
        time.sleep(due_seconds)
        current = load_config()
        if not current.get("enable", True):
            return 0
        handle_report(current, run_check(current))


def run_once() -> int:
    cfg = load_config()
    reports = run_check(cfg)
    prev = load_state().get("hosts") or {}
    statuses = {
        host: overall_status(report, prev.get(host))
        for host, report in reports.items()
    }
    status = aggregate_status(statuses)
    print(json.dumps({"status": status, "reports": reports}, indent=2))
    handle_report(cfg, reports)
    return 0 if status in ("ok", "starting", "empty") else 1


def main() -> int:
    argv = sys.argv[1:]
    if "--once" in argv:
        return run_once()
    cfg = load_config()
    if not cfg.get("enable", True):
        log("disabled in config")
        return 0
    lock = acquire_lock()
    if lock is None:
        return 0
    try:
        if cfg.get("tray") and wait_for_display():
            try:
                return run_tray(cfg)
            except Exception as exc:
                log(f"tray failed ({exc}); background checks only")
        return run_headless(cfg)
    finally:
        try:
            lock.close()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())