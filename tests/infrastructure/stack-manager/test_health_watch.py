"""stack-manager health watcher — pure logic (no PySide6, no Docker daemon).

Imports the watcher module straight from the nixos/ tree. Bytecode writing is
off so a green run never leaves __pycache__ inside the deployed tree.
"""

import importlib.util
import json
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


def test_steady_created_container_is_benign():
    c = _container(name="hx", state="created", health="-")
    assert watch.benign_stopped(c, "created|-")
    report = {"daemon": True, "containers": [c, _container(name="portfolio")]}
    prev = {"fingerprints": {"hx": "created|-", "portfolio": "running|healthy"}}
    assert watch.problem_containers(report, prev) == []
    assert watch.overall_status(report, prev) == "ok"


def test_newly_created_container_is_flagged():
    c = _container(name="fresh", state="created", health="-")
    report = {"daemon": True, "containers": [c]}
    prev = {"fingerprints": {}}
    assert [x["name"] for x in watch.problem_containers(report, prev)] == ["fresh"]


def test_problem_line_created_reads_never_started():
    assert (
        watch._problem_line(_container(name="hx", state="created", health="-"))
        == "✗ hx — NEVER STARTED (created)"
    )


def test_normalize_state_migrates_flat_v1_state():
    flat = {"fingerprints": {"x": "running|healthy"}, "daemonUp": True, "status": "ok"}
    assert watch._normalize_state(flat) == {"hosts": {"local": flat}}
    assert watch._normalize_state({}) == {"hosts": {}}
    v2 = {"hosts": {"local": flat}, "status": "ok"}
    assert watch._normalize_state(v2) == v2


def test_aggregate_status_worst_wins():
    assert watch.aggregate_status({"local": "ok", "h": "down"}) == "down"
    assert watch.aggregate_status({"local": "ok", "h": "error"}) == "error"
    assert watch.aggregate_status({"local": "ok", "h": "starting"}) == "starting"
    assert watch.aggregate_status({"local": "ok"}) == "ok"


def test_problem_line_carries_remote_host_label():
    container = _container(name="onprem-api", state="exited", health="-")
    container["host"] = "docker@192.168.178.33"
    assert (
        watch._problem_line(container)
        == "✗ [192.168.178.33] onprem-api — STOPPED (exited)"
    )
    assert watch._recovered_line({"name": "svc", "host": "local"}) == "✓ svc — healthy again"


def test_fleet_status_text_labels_remote_hosts():
    reports = {
        "local": {"daemon": True, "containers": [_container()]},
        "docker@192.168.178.33": {
            "daemon": True,
            "containers": [_container(name="svc", state="exited", health="-")],
        },
    }
    prev = {
        "local": {"fingerprints": {"svc": "running|healthy"}, "daemonUp": True},
        "docker@192.168.178.33": {"fingerprints": {"svc": "running|-"}, "daemonUp": True},
    }
    text = watch.fleet_status_text(reports, prev)
    assert text.startswith("Stacks healthy (1 containers)")
    assert "192.168.178.33: 1/1 containers unhealthy or stopped: svc" in text


def test_first_poll_without_baseline_settles_to_starting(monkeypatch, tmp_path):
    monkeypatch.setattr(watch, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(watch, "notify", lambda *a, **k: None)
    reports = {
        "local": {"daemon": True, "containers": [_container()]},
        "docker@192.168.178.33": {
            "daemon": True,
            "containers": [_container(name="svc", state="exited", health="-")],
        },
    }
    # No baseline anywhere yet: recording, not a problem verdict (yellow).
    assert watch.handle_report({"notify": True}, reports) == "starting"
    text = watch.fleet_status_text(reports, {})
    assert "Recording baseline (1 containers)" in text
    assert "192.168.178.33: Recording baseline" in text
    # Second poll compares against the saved baseline: steady exited is benign.
    assert watch.handle_report({"notify": True}, reports) == "ok"


def test_parse_inspect_lines_reads_stack_labels():
    labels = json.dumps(
        {
            "com.docker.compose.project": "onprem",
            "traefik.http.routers.a.rule": "Host(`ai.example.com`) && PathPrefix(`/v1`)",
            "traefik.http.routers.b.rule": "Host(`ai.example.com`)",
        }
    )
    out = watch._parse_inspect_lines(f"/onprem-api\trunning\thealthy\t0\t{labels}\n")
    assert out == [
        {
            "name": "onprem-api",
            "state": "running",
            "health": "healthy",
            "restarts": 0,
            "project": "onprem",
            "domains": ["ai.example.com"],
        }
    ]
    # 4-field lines (older payload) still parse without stack keys.
    out = watch._parse_inspect_lines("/svc\trunning\thealthy\t0\n")
    assert out == [
        {"name": "svc", "state": "running", "health": "healthy", "restarts": 0}
    ]


def test_stack_labels_tolerates_junk():
    assert watch._stack_labels("null") == {}
    assert watch._stack_labels("not json") == {}
    assert watch._stack_labels(
        json.dumps({"traefik.http.routers.x.rule": "Host(`a.b`) && PathPrefix(`/x`)"})
    ) == {"domains": ["a.b"]}
    assert watch._stack_labels(json.dumps({"com.docker.compose.project": "p"})) == {
        "project": "p"
    }


def test_stack_groups_and_lines():
    report = {
        "daemon": True,
        "containers": [
            {
                "name": "web",
                "state": "running",
                "health": "healthy",
                "restarts": 0,
                "project": "site",
                "domains": ["shift.fr4iser.com"],
            },
            {
                "name": "db",
                "state": "running",
                "health": "healthy",
                "restarts": 0,
                "project": "site",
            },
            {
                "name": "api",
                "state": "exited",
                "health": "-",
                "restarts": 0,
                "project": "onprem",
                "domains": ["ai.example.com"],
            },
            {"name": "loose", "state": "created", "health": "-", "restarts": 0},
        ],
    }
    prev = {
        "fingerprints": {
            "web": "running|healthy",
            "db": "running|healthy",
            "api": "running|-",
            "loose": "created|-",
        },
        "daemonUp": True,
    }
    rows = watch.stack_groups(report, prev)
    assert rows[0]["name"] == "onprem"  # problem stack first
    by_name = {g["name"]: g for g in rows}
    assert by_name["site"]["bad"] == [] and by_name["site"]["running"] == 2
    assert watch.stack_line(by_name["site"]) == "✓ site — shift.fr4iser.com — healthy (2/2)"
    assert (
        watch.stack_line(by_name["onprem"])
        == "✗ onprem — ai.example.com — 1/1 unhealthy: api (exited)"
    )
    assert watch.stack_line(by_name["(no stack)"]) == "○ (no stack) — stopped (1)"
    assert watch.stack_groups({"daemon": False, "containers": []}, None) == []


def test_collect_containers_remote_parses_and_handles_ssh_failure(monkeypatch):
    class Proc:
        def __init__(self, rc, out="", err=""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        remote = argv[-1]
        if "docker ps -aq" in remote:
            return Proc(0, "/aaa\n/bbb\n")
        return Proc(0, "/aaa\trunning\thealthy\t0\n/bbb\texited\t-\t2\n")

    monkeypatch.setattr(watch.subprocess, "run", fake_run)
    report = watch.collect_containers_remote("docker@core")
    assert report["daemon"] is True and report["error"] is None
    assert report["containers"] == [
        {"name": "aaa", "state": "running", "health": "healthy", "restarts": 0},
        {"name": "bbb", "state": "exited", "health": "-", "restarts": 2},
    ]
    assert calls[0][:4] == ["ssh", "-o", "BatchMode=yes", "-o"]

    monkeypatch.setattr(
        watch.subprocess,
        "run",
        lambda argv, **kw: Proc(255, "", "ssh: connect to host core port 22: refused"),
    )
    down = watch.collect_containers_remote("docker@core")
    assert down["daemon"] is False and "refused" in down["error"]


def test_handle_report_pages_remote_transition_once(monkeypatch, tmp_path):
    monkeypatch.setattr(watch, "cache_dir", lambda: tmp_path)
    sent = []
    monkeypatch.setattr(
        watch, "notify", lambda title, body, urgency="normal": sent.append((title, body, urgency))
    )
    cfg = {"notify": True}
    good_local = {"daemon": True, "containers": [_container()]}
    good_remote = {"daemon": True, "containers": [_container(name="svc")]}
    watch.handle_report(cfg, {"local": good_local, "docker@core": good_remote})
    assert sent == []  # first run records the baseline, stays silent

    broken_remote = {
        "daemon": True,
        "containers": [_container(name="svc", state="exited", health="-")],
    }
    status = watch.handle_report(cfg, {"local": good_local, "docker@core": broken_remote})
    assert status == "down"
    assert sent == [("Stack unhealthy (1)", "✗ [core] svc — STOPPED (exited)", "critical")]
    state = watch.load_state()
    assert set(state["hosts"]) == {"local", "docker@core"}


def _job(name="job", exitcode=0, oneoff=True):
    """One-shot job container as produced by the 6-field inspect payload."""
    c = {"name": name, "state": "exited", "health": "-", "restarts": 0}
    if oneoff:
        c["oneoff"] = True
    if exitcode is not None:
        c["exitcode"] = exitcode
    return c


def test_parse_inspect_lines_reads_exitcode_and_oneoff():
    labels = json.dumps({"com.ncc.health.oneoff": "true"})
    out = watch._parse_inspect_lines(f"/ssc-scan-e092beb5\texited\t-\t0\t{labels}\t0\n")
    assert out == [
        {
            "name": "ssc-scan-e092beb5",
            "state": "exited",
            "health": "-",
            "restarts": 0,
            "oneoff": True,
            "exitcode": 0,
        }
    ]
    # 5-field line: oneoff is read, exitcode stays absent (older payload).
    out = watch._parse_inspect_lines(f"/job\texited\t-\t0\t{labels}\n")
    assert out == [
        {"name": "job", "state": "exited", "health": "-", "restarts": 0, "oneoff": True}
    ]


def test_classify_finished_needs_declaration_and_clean_exit():
    assert watch.classify(_job()) == "finished"
    assert watch.classify(_job(exitcode=137)) == "down"
    assert watch.classify(_job(exitcode=None)) == "down"
    assert watch.classify(_job(oneoff=False)) == "down"  # undeclared: status quo
    created = {
        "name": "job", "state": "created", "health": "-", "restarts": 0,
        "oneoff": True, "exitcode": 0,
    }
    assert watch.classify(created) == "down"


def test_oneoff_success_notifies_finished_once():
    report = {"daemon": True, "containers": [_job()]}
    # Seen running before, now exited(0): announce the transition.
    prev = {"fingerprints": {"job": "running|-"}, "daemonUp": True}
    result = watch.diff_transitions(prev, report)
    assert [c["name"] for c in result["newly_finished"]] == ["job"]
    assert result["newly_problem"] == []
    # First sighting already exited(0) (window missed): still announced.
    result = watch.diff_transitions({"fingerprints": {}, "daemonUp": True}, report)
    assert [c["name"] for c in result["newly_finished"]] == ["job"]
    # Lingering finished container: fingerprint matches → stays quiet.
    result = watch.diff_transitions(
        {"fingerprints": {"job": "exited|-"}, "daemonUp": True}, report
    )
    assert result["newly_finished"] == []


def test_oneoff_failure_is_critical_with_exit_code():
    failed = _job(exitcode=137)
    prev = {"fingerprints": {"job": "running|-"}, "daemonUp": True}
    result = watch.diff_transitions(prev, {"daemon": True, "containers": [failed]})
    assert [c["name"] for c in result["newly_problem"]] == ["job"]
    assert result["newly_finished"] == []
    assert watch._problem_line(failed) == "✗ job — JOB FAILED (exit 137)"


def test_problem_line_shows_exit_code_for_plain_exited():
    c = {"name": "svc", "state": "exited", "health": "-", "restarts": 0, "exitcode": 2}
    assert watch._problem_line(c) == "✗ svc — STOPPED (exited, exit 2)"
    # Exit 0 without declaration: message stays unchanged (status quo).
    c0 = {"name": "svc", "state": "exited", "health": "-", "restarts": 0, "exitcode": 0}
    assert watch._problem_line(c0) == "✗ svc — STOPPED (exited)"


def test_finished_line_and_notification():
    c = _job(name="ssc-scan-e092beb5")
    c["host"] = "docker@core"
    assert watch._finished_line(c) == "✓ [core] ssc-scan-e092beb5 — finished (exit 0)"
    result = {
        "newly_problem": [],
        "newly_finished": [c],
        "recovered": [],
        "daemon_lost": False,
        "daemon_returned": False,
        "first_run": False,
    }
    sent = []
    original = watch.notify
    watch.notify = lambda title, body, urgency="normal": sent.append((title, body, urgency))
    try:
        watch.notify_transitions({"notify": True}, result)
    finally:
        watch.notify = original
    assert sent == [
        (
            "Stack job finished (1)",
            "✓ [core] ssc-scan-e092beb5 — finished (exit 0)",
            "normal",
        )
    ]


def test_stack_groups_counts_finished():
    report = {
        "daemon": True,
        "containers": [
            {**_job(name="job1"), "project": "jobs"},
            {**_job(name="job2"), "project": "jobs"},
            {**_container(name="web"), "project": "jobs"},
        ],
    }
    rows = watch.stack_groups(report, {"fingerprints": {}, "daemonUp": True})
    by_name = {g["name"]: g for g in rows}
    assert by_name["jobs"]["total"] == 3
    assert by_name["jobs"]["finished"] == 2 and by_name["jobs"]["running"] == 1
    assert watch.stack_line(by_name["jobs"]) == "✓ jobs — healthy (1/3)"
    only_jobs = {"daemon": True, "containers": [_job(name="a"), _job(name="b")]}
    rows = watch.stack_groups(only_jobs, {"fingerprints": {}, "daemonUp": True})
    assert rows[0]["finished"] == 2
    assert watch.stack_line(rows[0]) == "○ (no stack) — finished (2)"


def test_handle_report_announces_finished_job_once(monkeypatch, tmp_path):
    monkeypatch.setattr(watch, "cache_dir", lambda: tmp_path)
    sent = []
    monkeypatch.setattr(
        watch, "notify", lambda title, body, urgency="normal": sent.append((title, body, urgency))
    )
    cfg = {"notify": True}
    running = {
        "daemon": True,
        "containers": [_container(name="job", state="running", health="-")],
    }
    watch.handle_report(cfg, {"local": running})  # baseline: silent
    assert sent == []
    done = {"daemon": True, "containers": [_job(name="job")]}
    status = watch.handle_report(cfg, {"local": done})
    assert status == "ok"  # finished is not a problem → tray stays green
    assert sent == [("Stack job finished (1)", "✓ job — finished (exit 0)", "normal")]
    sent.clear()
    status = watch.handle_report(cfg, {"local": done})
    assert sent == []  # lingering finished container: no repeat


def test_parse_ports_reads_bindings():
    blob = json.dumps(
        {
            "8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}],
            "2283/tcp": [{"HostIp": "127.0.0.1", "HostPort": "2283"}],
        }
    )
    assert watch._parse_ports(blob) == [
        {"host_ip": "0.0.0.0", "host_port": "8080", "container_port": "8080", "proto": "tcp"},
        {"host_ip": "127.0.0.1", "host_port": "2283", "container_port": "2283", "proto": "tcp"},
    ]
    assert watch._parse_ports("{}") == []
    assert watch._parse_ports("null") == []
    assert watch._parse_ports("not json") == []
    assert watch._parse_ports("") == []


def test_port_label_locales_loopback():
    assert watch._port_label({"host_ip": "127.0.0.1", "host_port": "2283"}) == "localhost:2283"
    assert watch._port_label({"host_ip": "0.0.0.0", "host_port": "8080"}) == "8080"
    assert watch._port_label({"host_ip": "", "host_port": "80"}) == "80"
    assert watch._port_label({"host_ip": "192.168.1.5", "host_port": "9000"}) == "192.168.1.5:9000"


def test_parse_inspect_lines_reads_ports():
    labels = json.dumps({"com.docker.compose.project": "immich"})
    ports = json.dumps({"2283/tcp": [{"HostIp": "127.0.0.1", "HostPort": "2283"}]})
    out = watch._parse_inspect_lines(f"/immich\trunning\thealthy\t0\t{labels}\t0\t{ports}\n")
    assert out[0]["ports"] == [
        {"host_ip": "127.0.0.1", "host_port": "2283", "container_port": "2283", "proto": "tcp"}
    ]
    # 6-field line: no ports key (older payload).
    out = watch._parse_inspect_lines(f"/immich\trunning\thealthy\t0\t{labels}\t0\n")
    assert "ports" not in out[0]


def test_stack_groups_collects_port_labels():
    c1 = {
        "name": "web", "state": "running", "health": "healthy", "restarts": 0,
        "project": "site",
        "ports": [
            {"host_ip": "0.0.0.0", "host_port": "8080"},
            {"host_ip": "127.0.0.1", "host_port": "8080"},
        ],
    }
    c2 = {
        "name": "web2", "state": "running", "health": "healthy", "restarts": 0,
        "project": "site",
        "ports": [{"host_ip": "0.0.0.0", "host_port": "8080"}],
    }
    rows = watch.stack_groups(
        {"daemon": True, "containers": [c1, c2]}, {"fingerprints": {}, "daemonUp": True}
    )
    assert rows[0]["ports"] == ["8080", "localhost:8080"]  # deduped + sorted


def test_stack_line_shows_ports_when_no_domains():
    group = {
        "name": "api", "domains": [], "ports": ["localhost:8080"],
        "total": 1, "running": 1, "finished": 0, "bad": [],
    }
    assert watch.stack_line(group) == "✓ api — localhost:8080 — healthy (1/1)"
    many = {
        "name": "api", "domains": [], "ports": ["80", "443", "localhost:8080", "9000"],
        "total": 1, "running": 1, "finished": 0, "bad": [],
    }
    assert watch.stack_line(many) == "✓ api — 80, 443, +2 — healthy (1/1)"
    both = {
        "name": "immich", "domains": ["photos.fr4iser.com"], "ports": ["localhost:2283"],
        "total": 2, "running": 2, "finished": 0, "bad": [],
    }
    assert watch.stack_line(both) == "✓ immich — photos.fr4iser.com — healthy (2/2)"


def test_show_rows_filter():
    rows = [
        {"name": "a", "running": 1, "bad": [], "total": 1},
        {"name": "b", "running": 0, "bad": [], "total": 1},
        {"name": "c", "running": 0, "bad": [{"name": "c"}], "total": 1},
    ]
    assert [g["name"] for g in watch._show_rows(rows, "all")] == ["a", "b", "c"]
    assert [g["name"] for g in watch._show_rows(rows, "running")] == ["a"]
    assert [g["name"] for g in watch._show_rows(rows, "problems")] == ["c"]
    assert [g["name"] for g in watch._show_rows(rows, "garbage")] == ["a", "b", "c"]