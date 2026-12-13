"""stack-manager health watcher — pure logic (no PySide6, no Docker daemon).

Imports the watcher module straight from the nixos/ tree. Bytecode writing is
off so a green run never leaves __pycache__ inside the deployed tree.
"""

import importlib.util
import sys
from pathlib import Path

sys.dont_write_bytecode = True

_WATCH_PY = (
    Path(__file__).resolve().parents[3]
    / "nixos"
    / "modules"
    / "infrastructure"
    / "stack-manager"
    / "components"
    / "health-watcher"
    / "watch.py"
)


def _load_watch():
    spec = importlib.util.spec_from_file_location("stack_health_watch", _WATCH_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


watch = _load_watch()


def _container(name="svc", state="running", health="healthy", restarts=0):
    return {"name": name, "state": state, "health": health, "restarts": restarts}


def test_parse_interval():
    assert watch.parse_interval("30s") == 30
    assert watch.parse_interval("5m") == 300
    assert watch.parse_interval("1h") == 3600
    assert watch.parse_interval("garbage") == 300
    assert watch.parse_interval("") == 300
    assert watch.parse_interval("0m") == 300


def test_classify_severities():
    assert watch.classify(_container(health="healthy")) == "ok"
    assert watch.classify(_container(health="-")) == "ok"
    assert watch.classify(_container(health=None)) == "ok"
    assert watch.classify(_container(health="unhealthy")) == "unhealthy"
    assert watch.classify(_container(health="starting")) == "starting"
    assert watch.classify(_container(state="exited", health="-")) == "down"
    assert watch.classify(_container(state="restarting", health="-")) == "down"
    assert watch.classify(_container(state="dead", health="-")) == "down"


def test_overall_status():
    assert watch.overall_status({"daemon": True, "containers": [_container()]}) == "ok"
    assert (
        watch.overall_status(
            {"daemon": True, "containers": [_container(health="unhealthy")]}
        )
        == "unhealthy"
    )
    assert (
        watch.overall_status({"daemon": True, "containers": [_container(state="exited")]})
        == "down"
    )
    assert (
        watch.overall_status(
            {"daemon": True, "containers": [_container(health="starting")]}
        )
        == "starting"
    )
    assert watch.overall_status({"daemon": True, "containers": []}) == "empty"
    assert watch.overall_status({"daemon": False, "containers": []}) == "daemon-down"
    assert watch.overall_status({"daemon": False, "error": "x", "containers": []}) == "error"


def test_first_run_records_baseline_without_notifications():
    result = watch.diff_transitions(
        None,
        {"daemon": True, "containers": [_container(state="exited", health="-")]},
    )
    assert result["first_run"] is True
    assert result["newly_problem"] == []
    assert result["recovered"] == []
    assert result["daemon_lost"] is False


def test_newly_problem_transition():
    prev = {"fingerprints": {"svc": "running|healthy"}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container(health="unhealthy")]}
    result = watch.diff_transitions(prev, report)
    assert [c["name"] for c in result["newly_problem"]] == ["svc"]
    assert result["recovered"] == []


def test_new_exited_container_is_silent():
    # One-shot jobs and never-started containers exit by design — no page.
    prev = {"fingerprints": {}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container(state="exited", health="-")]}
    result = watch.diff_transitions(prev, report)
    assert result["newly_problem"] == []


def test_running_to_exited_notifies():
    prev = {"fingerprints": {"svc": "running|-"}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container(state="exited", health="-")]}
    result = watch.diff_transitions(prev, report)
    assert [c["name"] for c in result["newly_problem"]] == ["svc"]


def test_new_unhealthy_container_notifies():
    prev = {"fingerprints": {}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container(health="unhealthy")]}
    result = watch.diff_transitions(prev, report)
    assert [c["name"] for c in result["newly_problem"]] == ["svc"]


def test_overall_with_history_exempts_steady_exited():
    report = {
        "daemon": True,
        "containers": [
            _container(),
            _container(name="oneshot", state="exited", health="-"),
        ],
    }
    steady = {
        "fingerprints": {"svc": "running|healthy", "oneshot": "exited|-"},
        "daemonUp": True,
    }
    assert watch.overall_status(report, steady) == "ok"
    # The one-shot died while being watched → real problem.
    died = {
        "fingerprints": {"svc": "running|healthy", "oneshot": "running|-"},
        "daemonUp": True,
    }
    assert watch.overall_status(report, died) == "down"


def test_status_text_uses_problem_containers():
    report = {
        "daemon": True,
        "containers": [
            _container(),
            _container(name="oneshot", state="exited", health="-"),
        ],
    }
    steady = {
        "fingerprints": {"svc": "running|healthy", "oneshot": "exited|-"},
        "daemonUp": True,
    }
    status = watch.overall_status(report, steady)
    assert "oneshot" not in watch.status_text(status, report, steady)


def test_recovery_transition():
    prev = {"fingerprints": {"svc": "running|unhealthy"}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container(health="healthy")]}
    result = watch.diff_transitions(prev, report)
    assert [c["name"] for c in result["recovered"]] == ["svc"]
    assert result["newly_problem"] == []


def test_starting_is_not_recovery():
    prev = {"fingerprints": {"svc": "running|unhealthy"}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container(health="starting")]}
    result = watch.diff_transitions(prev, report)
    assert result["recovered"] == []
    assert result["newly_problem"] == []


def test_unchanged_state_is_quiet():
    prev = {"fingerprints": {"svc": "running|healthy"}, "daemonUp": True}
    report = {"daemon": True, "containers": [_container()]}
    result = watch.diff_transitions(prev, report)
    assert result["newly_problem"] == []
    assert result["recovered"] == []


def test_daemon_transitions():
    prev_up = {"fingerprints": {}, "daemonUp": True}
    lost = watch.diff_transitions(prev_up, {"daemon": False, "containers": []})
    assert lost["daemon_lost"] is True
    assert lost["newly_problem"] == []

    prev_down = {"fingerprints": {}, "daemonUp": False}
    returned = watch.diff_transitions(
        prev_down, {"daemon": True, "containers": [_container()]}
    )
    assert returned["daemon_returned"] is True


def test_status_text_lists_problem_names():
    report = {
        "daemon": True,
        "containers": [
            _container(name="good"),
            _container(name="bad", state="exited", health="-"),
        ],
    }
    text = watch.status_text(watch.overall_status(report), report)
    assert "bad" in text
    assert "1/2" in text


def test_status_text_healthy():
    report = {"daemon": True, "containers": [_container()]}
    assert "healthy" in watch.status_text("ok", report)


def test_problem_line_one_clear_line_per_stack():
    assert (
        watch._problem_line(_container(name="portfolio", health="unhealthy"))
        == "✗ portfolio — UNHEALTHY (healthcheck)"
    )
    assert (
        watch._problem_line(_container(name="onprem-api", state="exited", health="-"))
        == "✗ onprem-api — STOPPED (exited)"
    )
    assert (
        watch._problem_line(
            _container(name="hx", state="restarting", health="-", restarts=3)
        )
        == "✗ hx — RESTARTING (3 restarts)"
    )
    assert watch._recovered_line(_container(name="svc")) == "✓ svc — healthy again"


def test_multi_problem_body_is_one_line_per_container():
    problems = [
        _container(name="a", state="exited", health="-"),
        _container(name="b", health="unhealthy"),
    ]
    result = {
        "newly_problem": problems,
        "recovered": [],
        "daemon_lost": False,
        "daemon_returned": False,
        "first_run": False,
    }
    sent = []
    original_notify = watch.notify
    watch.notify = lambda title, body, urgency="normal": sent.append((title, body, urgency))
    try:
        watch.notify_transitions({"notify": True}, result)
    finally:
        watch.notify = original_notify
    assert sent == [
        ("Stack unhealthy (2)", "✗ a — STOPPED (exited)\n✗ b — UNHEALTHY (healthcheck)", "critical")
    ]