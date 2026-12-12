#!/usr/bin/env python3
"""Desktop-start / scheduled NCC update watch: notify, optional tray.

Host defaults: /etc/ncc/update-watch.json
This user:     ~/.config/ncc/update-watch.json (GUI settings override)

The check itself is ``ncc-update-check``: public Git repo ahead of this PC.
No GitHub account. NixOS YY.MM is ``ncc system check-release``, not this watch.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import stat
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

DEFAULTS: dict = {
    "enable": True,
    "checkAtStartup": True,
    "checkInterval": "daily",
    "checkGithub": True,
    "notify": True,
    "tray": True,
    "repoUrl": "https://github.com/fr4iser90/NixOSControlCenter.git",
    "branch": "main",
    "localSourceDir": "",
    "autoBuild": False,
}

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_PERIODS = {"hourly": 3600.0, "daily": 86400.0, "weekly": 604800.0}
# Notify when GitHub is ahead or the histories diverged.
# Update now only when GitHub is a fast-forward ahead of this PC.
_NOTIFY = {"update-available", "diverged"}
_UPDATE = {"update-available"}
_POLL_SECONDS = 30.0


def log(msg: str) -> None:
    print(f"ncc-update-watch: {msg}", file=sys.stderr, flush=True)


def due(spec: str, last: datetime | None, now: datetime) -> bool:
    """Whether a scheduled check should run at ``now``.

    ``hourly`` / ``daily`` / ``weekly`` are periods since the last finished check.
    With no last check, a period is not due (the desktop-start check is separate).
    ``HH:MM`` is due once the local clock has passed that time today and the last
    check is older than today's slot, including after the machine was asleep.
    ``off`` / empty never repeats.
    """
    raw = (spec or "").strip().lower()
    if raw in ("", "off", "none", "false"):
        return False
    if raw in _PERIODS:
        if last is None:
            return False
        return (now - last).total_seconds() >= _PERIODS[raw]
    match = _TIME_RE.fullmatch((spec or "").strip())
    if not match:
        return False
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return False
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < target:
        return False
    if last is None:
        return True
    return last < target


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    etc = Path(os.environ.get("NCC_WATCH_CONFIG", "/etc/ncc/update-watch.json"))
    user = Path.home() / ".config" / "ncc" / "update-watch.json"
    for src in (_read_json(etc), _read_json(user)):
        for key, value in src.items():
            if key in DEFAULTS and value is not None:
                cfg[key] = value
    return cfg


def cache_dir() -> Path:
    path = Path.home() / ".cache" / "ncc"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_state() -> dict:
    return _read_json(cache_dir() / "update-watch-state.json")


def save_state(state: dict) -> None:
    path = cache_dir() / "update-watch-state.json"
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def parse_checked_at(state: dict) -> datetime | None:
    raw = state.get("checkedAt")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def stamp_checked(state: dict) -> None:
    state["checkedAt"] = datetime.now().replace(microsecond=0).isoformat()


def interval_due(cfg: dict, state: dict, now: datetime | None = None) -> bool:
    return due(str(cfg.get("checkInterval") or ""), parse_checked_at(state), now or datetime.now())


def ensure_period_baseline(cfg: dict) -> None:
    """Start a hourly/daily/weekly period from now when desktop-start check is off."""
    spec = str(cfg.get("checkInterval") or "").strip().lower()
    if spec not in _PERIODS:
        return
    state = load_state()
    if parse_checked_at(state) is not None:
        return
    stamp_checked(state)
    save_state(state)


def fingerprint(report: dict) -> str:
    github = report.get("github") if isinstance(report.get("github"), dict) else {}
    nixos = report.get("nixos") if isinstance(report.get("nixos"), dict) else {}
    return "|".join(
        [
            str(report.get("status") or ""),
            str(github.get("status") or ""),
            str(github.get("remote") or ""),
            str(nixos.get("status") or ""),
            str(nixos.get("latest") or ""),
        ]
    )


def report_summary(report: dict) -> str:
    summary = str(report.get("summary") or "").strip()
    if summary:
        return summary
    return str(report.get("status") or "unknown")


def acquire_lock():
    handle = open(cache_dir() / "update-watch.lock", "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        log("already running")
        return None
    return handle


def run_check(cfg: dict) -> dict:
    binary = os.environ.get("NCC_UPDATE_CHECK", "ncc-update-check")
    cmd = [binary, "--json"]
    if not cfg.get("checkGithub", True):
        cmd.append("--skip-github")
    env = os.environ.copy()
    branch = str(cfg.get("branch") or "main")
    repo = str(cfg.get("repoUrl") or "")
    local_dir = str(cfg.get("localSourceDir") or "")
    if branch:
        env["NCC_WATCH_BRANCH"] = branch
    if repo:
        env["NCC_WATCH_REPO"] = repo
    if local_dir:
        env["NCC_WATCH_LOCAL_DIR"] = local_dir
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=45,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "error", "summary": f"Update check failed: {exc}"}
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        detail = (proc.stderr or proc.stdout or "update check returned no JSON").strip()
        return {"status": "error", "summary": detail[:500]}
    if not isinstance(data, dict):
        return {"status": "error", "summary": "update check returned unexpected JSON"}
    return data


def check_with_retry(cfg: dict, tries: int = 3) -> dict:
    report: dict = {"status": "error", "summary": "update check did not run"}
    for attempt in range(tries):
        report = run_check(cfg)
        if report.get("status") != "error":
            return report
        if attempt + 1 < tries:
            time.sleep(5 * (attempt + 1))
    return report


def notify(title: str, body: str) -> None:
    binary = os.environ.get("NCC_NOTIFY_SEND") or shutil.which("notify-send")
    if not binary:
        log(f"{title}: {body}")
        return
    subprocess.run(
        [binary, "-a", "NCC", "-u", "normal", title, body],
        check=False,
    )


def actionable(report: dict) -> bool:
    github = report.get("github") if isinstance(report.get("github"), dict) else {}
    return str(github.get("status") or "") in _NOTIFY


def handle_report(cfg: dict, report: dict, *, manual: bool) -> None:
    summary = report_summary(report)
    log(summary.replace("\n", " | "))
    state = load_state()
    fp = fingerprint(report)
    should_notify = bool(cfg.get("notify", True)) and actionable(report)
    if should_notify and (manual or fp != state.get("fingerprint")):
        notify("System update", summary)
        state["fingerprint"] = fp
    elif not actionable(report):
        state["fingerprint"] = fp
    state["status"] = report.get("status")
    stamp_checked(state)
    save_state(state)


def update_argv(cfg: dict, report: dict) -> list[str] | None:
    """System update from the public repo. Does not bump the NixOS release."""
    github = report.get("github") if isinstance(report.get("github"), dict) else {}
    gh_status = str(github.get("status") or "")
    branch = str(github.get("branch") or cfg.get("branch") or "main")
    if gh_status not in _UPDATE:
        return None
    if not _BRANCH_RE.fullmatch(branch) or branch.startswith("-"):
        return None
    argv = [
        "sudo",
        "ncc",
        "system",
        "update",
        "--yes",
        "--remote",
        "--branch",
        branch,
    ]
    if cfg.get("autoBuild"):
        argv.append("--auto-build")
    return argv


def terminal_argv(command: str) -> list[str] | None:
    names: list[str] = []
    env_term = os.environ.get("TERMINAL", "").strip()
    if env_term:
        names.append(env_term.split()[0])
    names.extend(
        [
            "kitty",
            "alacritty",
            "foot",
            "wezterm",
            "ghostty",
            "konsole",
            "xfce4-terminal",
            "gnome-terminal",
            "xterm",
        ]
    )
    for name in names:
        path = shutil.which(name)
        if not path:
            continue
        base = os.path.basename(path)
        if base == "gnome-terminal":
            return [path, "--", "bash", "-lc", command]
        return [path, "-e", "bash", "-lc", command]
    return None


def launch_update(cfg: dict, report: dict) -> None:
    argv = update_argv(cfg, report)
    if not argv:
        github = report.get("github") if isinstance(report.get("github"), dict) else {}
        status = str(github.get("status") or "")
        if status == "diverged":
            notify(
                "System update",
                "GitHub and this PC have diverged. Update now stays off.",
            )
        elif status == "differs":
            notify("System update", "Could not tell whether GitHub is ahead.")
        else:
            notify("System update", "The public repo matches this PC.")
        return
    command = " ".join(shlex.quote(part) for part in argv)
    command += '; echo; read -r -p "Press Enter to close..." _'
    term = terminal_argv(command)
    if term is None:
        notify(
            "System update",
            "No terminal found. Run: sudo ncc system update --yes --remote",
        )
        return
    subprocess.Popen(term, start_new_session=True)


def _adopt_display_from_runtime() -> bool:
    """Set WAYLAND_DISPLAY from the socket file when the variable is unset.

    A user service does not receive WAYLAND_DISPLAY from the compositor.
    The newest socket named ``wayland-N`` in ``$XDG_RUNTIME_DIR`` is the display.
    """
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return True
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    os.environ.setdefault("XDG_RUNTIME_DIR", runtime)
    newest: tuple[float, str] | None = None
    try:
        names = os.listdir(runtime)
    except OSError:
        names = []
    for name in names:
        if not name.startswith("wayland-") or name.endswith(".lock"):
            continue
        path = os.path.join(runtime, name)
        try:
            st = os.stat(path, follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISSOCK(st.st_mode):
            continue
        if newest is None or st.st_mtime >= newest[0]:
            newest = (st.st_mtime, name)
    if newest is None:
        return False
    os.environ["WAYLAND_DISPLAY"] = newest[1]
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

    colors = {
        "current": "#3DDC97",
        "local-ahead": "#7AA2F7",
        "update-available": "#E6A23C",
        "diverged": "#E6A23C",
        "differs": "#E6A23C",
        "error": "#E06C75",
    }
    color = QColor(colors.get(status, "#8B93A7"))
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
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("ncc-update-watch")
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log("no system tray; background checks only")
        return run_headless(cfg)

    class Bridge(QObject):
        ready = Signal(object, bool)

    bridge = Bridge()
    tray = QSystemTrayIcon(_icon("unknown"))
    tray.setToolTip("NCC update watch")
    menu = QMenu()
    status_action = menu.addAction("Checking…")
    status_action.setEnabled(False)
    check_action = menu.addAction("Check now")
    update_action = menu.addAction("Update now")
    update_action.setEnabled(False)
    menu.addSeparator()
    quit_action = menu.addAction("Quit")
    tray.setContextMenu(menu)

    state: dict = {"report": {}, "busy": False}
    timer = QTimer()
    timer.setInterval(int(_POLL_SECONDS * 1000))

    def apply_report(report: dict, manual: bool) -> None:
        state["report"] = report
        status = str(report.get("status") or "unknown")
        summary = report_summary(report)
        tray.setIcon(_icon(status))
        tray.setToolTip(summary.replace("\n", " — ")[:200] or "NCC update watch")
        status_action.setText(summary.split("\n", 1)[0][:80] or status)
        update_action.setEnabled(update_argv(load_config(), report) is not None)
        handle_report(load_config(), report, manual=manual)

    def on_ready(report: object, manual: bool) -> None:
        state["busy"] = False
        if isinstance(report, dict):
            apply_report(report, manual)

    bridge.ready.connect(on_ready)

    def check_async(manual: bool) -> None:
        if state["busy"]:
            return
        state["busy"] = True
        current = load_config()

        def work() -> None:
            report = check_with_retry(current)
            bridge.ready.emit(report, manual)

        threading.Thread(target=work, daemon=True).start()

    def on_tick() -> None:
        current = load_config()
        if not current.get("enable", True):
            app.quit()
            return
        if interval_due(current, load_state()):
            check_async(False)

    timer.timeout.connect(on_tick)
    check_action.triggered.connect(lambda: check_async(True))
    update_action.triggered.connect(
        lambda: launch_update(load_config(), state["report"])
    )
    quit_action.triggered.connect(app.quit)
    tray.activated.connect(
        lambda reason: menu.popup(tray.geometry().center())
        if reason == QSystemTrayIcon.ActivationReason.Trigger
        else None
    )
    tray.show()
    if cfg.get("checkAtStartup", True):
        QTimer.singleShot(1500, lambda: check_async(False))
    else:
        ensure_period_baseline(cfg)
    timer.start()
    return app.exec()


def run_headless(cfg: dict) -> int:
    if cfg.get("checkAtStartup", True):
        handle_report(cfg, check_with_retry(cfg), manual=False)
    else:
        ensure_period_baseline(cfg)
    while True:
        time.sleep(_POLL_SECONDS)
        current = load_config()
        if not current.get("enable", True):
            return 0
        if interval_due(current, load_state()):
            handle_report(current, check_with_retry(current), manual=False)


def main() -> int:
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
