"""CLI entry: ncc-assistant [gui|chat|mcp|agent|jobs|presence|approve|knowledge|export|eval|tools|secrets|workspaces|templates|workflows|focus|workflow|github-agent|serve-openapi|tray]."""

from __future__ import annotations

import argparse
import json
import sys
from getpass import getpass
from pathlib import Path

from core.policy.auth import with_cached_credentials
from cli.chat import run_chat
from cli.cli_print import print_err, print_info, print_ok
from core.store.config import Settings, is_unlimited
from core.runtime.runtime import TOOL_DEFINITIONS, ToolRuntime


def _cmd_tools(args: argparse.Namespace) -> int:
    """List available tools."""
    if getattr(args, "json", False):
        from core.runtime.registry import get_registry
        registry = get_registry()
        tools = [
            {
                "name": t.name,
                "kind": t.kind,
                "description": t.description,
                "enabled": t.enabled,
                "source": t.source,
            }
            for t in registry.list_all()
        ]
        print(json.dumps(tools, indent=2))
    else:
        from core.runtime.registry import get_registry
        registry = get_registry()
        for t in registry.list_all():
            status = "+" if t.enabled else "-"
            print(f"[{status}] {t.name:40} {t.kind:8} {t.description[:50]}")
    return 0


def _cmd_tool(args: argparse.Namespace) -> int:
    """Invoke a single tool."""
    settings = with_cached_credentials(Settings.from_env(client_mode="chat"))
    runtime = ToolRuntime(settings)
    try:
        payload = json.loads(args.args)
    except json.JSONDecodeError as exc:
        print_err(f"Invalid --args JSON: {exc}")
        return 2
    result = runtime.call(args.name, payload)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok", True) else 1


def _cmd_agent_run(args: argparse.Namespace) -> int:
    """Run agent with a goal."""
    import os

    from core.runtime.agent import resolve_run_grant, run_agent
    from core.runtime.capacity import CapacityError, capacity_slot
    from harness import get_harness, looks_like_coding_goal, resolve_harness_name
    from core.policy.permissions import ENV_CONFIRM, narrow_confirm, set_process_confirm, set_process_grant

    settings = with_cached_credentials(Settings.from_env(client_mode="chat"))

    workflow_id = getattr(args, "workflow", None) or getattr(args, "playbook", None)
    workflow_goal = None
    workflow_max_steps = None
    if workflow_id:
        from core.catalogs.agent_templates import resolve_workflow_run

        wf = resolve_workflow_run(workflow_id)
        if not wf:
            print_err(f"Workflow not found: {workflow_id}")
            return 1
        workflow_goal = wf["goal"]
        if not args.profile and wf.get("profile"):
            args.profile = wf["profile"]
        if wf.get("dry_run"):
            args.dry_run = True
        workflow_max_steps = wf.get("max_steps")

    goal = args.goal or workflow_goal
    if not goal:
        print_err("--goal or --workflow required")
        return 1

    max_steps = args.max_steps or workflow_max_steps or settings.agent_max_steps
    force = getattr(args, "harness", None)
    tags = ["coding"] if looks_like_coding_goal(goal) else []
    hname = resolve_harness_name(tags=tags, force=force)

    grants = tuple(getattr(args, "grant", ()) or ())
    run_grant, grant_violations = resolve_run_grant(settings, grants)
    if grant_violations:
        for line in grant_violations:
            print_err(line)
        print_err("Grant refused — raise the host option or lower --grant.")
        return 2
    if hname != "native" and run_grant is not None:
        # External harnesses do not build an AgentRunner; publish the grant for their children.
        set_process_grant(run_grant)

    confirm_mode, confirm_violations = narrow_confirm(os.environ.get(ENV_CONFIRM), args.confirm)
    if confirm_violations:
        for line in confirm_violations:
            print_err(line)
        print_err("Confirm refused — --confirm may ask more than the host, never less.")
        return 2
    # Publish before anything reads it: the runtime answers a prompt from this, and an
    # external harness hands the same env to its child.
    set_process_confirm(confirm_mode)

    verbose = bool(getattr(args, "verbose", False))
    print_info(f"Starting agent with goal: {goal}")
    print_info(
        f"Harness: {hname}, "
        f"Max steps: {'unlimited' if is_unlimited(max_steps) else max_steps}, "
        f"Dry run: {args.dry_run}, Profile: {args.profile or 'default'}"
    )
    print_info(
        "Grant: "
        + (
            f"repo={run_grant.repo} system={run_grant.system} actor={run_grant.actor}"
            if run_grant is not None
            else "host default (none requested)"
        )
    )
    print_info(f"Confirm: {confirm_mode}")
    print_info("---")

    try:
        with capacity_slot(f"agent:{hname}"):
            if hname != "native":
                events = get_harness(hname).send(goal)
            else:
                events = run_agent(
                    goal,
                    settings,
                    max_steps=max_steps,
                    dry_run=args.dry_run,
                    profile=args.profile,
                    workflow=workflow_id,
                    grant=grants,
                )

            thinking_open = False
            for event in events:
                kind = event.get("kind")
                if kind == "job_started":
                    print_info(f"Job started: {event.get('job_id')}")
                elif kind == "skipped":
                    # A budget breach is not a failure and must not fail the unit: the run
                    # stopped before the LLM call, so nothing was spent and nothing broke.
                    print_info(
                        f"Skipped ({event.get('reason')}): {event.get('text') or 'budget reached'}"
                    )
                    if event.get("hint"):
                        print_info(str(event["hint"]))
                elif kind == "step":
                    limit = event.get("max_steps")
                    print_info(
                        f"Step {event.get('step')}"
                        if is_unlimited(limit)
                        else f"Step {event.get('step')}/{limit}"
                    )
                elif kind == "thinking_delta":
                    if verbose:
                        print_info(f"thinking: {event.get('text', '')[:200]}")
                    elif not thinking_open:
                        print_info("Thinking…")
                        thinking_open = True
                elif kind == "assistant":
                    thinking_open = False
                    print_info(f"Assistant: {event.get('text', '')[:500]}")
                elif kind == "assistant_delta":
                    thinking_open = False
                elif kind == "tool":
                    thinking_open = False
                    name = event.get("name")
                    if verbose:
                        print_info(f"Tool: {name}({json.dumps(event.get('args', {}))})")
                    else:
                        print_info(f"▸ {name}")
                elif kind == "tool_result":
                    text = event.get("text", "")
                    if verbose:
                        print_info(
                            f"Result: {text[:300]}{'...' if len(text) > 300 else ''}"
                        )
                    else:
                        print_info(
                            f"  ↳ {text[:120]}{'…' if len(text) > 120 else ''}"
                        )
                elif kind == "status":
                    if verbose:
                        print_info(
                            f"status: {event.get('text') or event.get('phase') or ''}"
                        )
                elif kind == "run_spawn":
                    print_info(
                        f"▸ Subagent: {event.get('title') or event.get('name') or 'child'}"
                    )
                elif kind == "agent_finish":
                    print_ok(f"Agent finished: {event.get('summary')}")
                    print_info(f"Success: {event.get('success')}")
                elif kind in ("error", "protocol_error"):
                    print_err(event.get("text", ""))
                elif kind == "job_finished":
                    print_ok(
                        f"Job {event.get('job_id')} completed "
                        f"(success={event.get('success')})"
                    )
                elif kind == "job_failed":
                    print_err(
                        f"Job {event.get('job_id')} failed: {event.get('error')}"
                    )
                elif kind == "job_cancelled":
                    print_info(f"Job {event.get('job_id')} cancelled")
    except CapacityError as exc:
        print_err(str(exc))
        return 1

    return 0


def _cmd_jobs_list(args: argparse.Namespace) -> int:
    """List jobs."""
    from core.store.jobs import get_job_store
    store = get_job_store()
    jobs = store.list_jobs(limit=args.limit)

    if getattr(args, "json", False):
        print(json.dumps([j.to_dict() for j in jobs], indent=2))
    else:
        for job in jobs:
            status_icon = {"completed": "+", "failed": "!", "running": "*", "cancelled": "x"}.get(job.status, "?")
            print(f"[{status_icon}] {job.id}  {job.status:10} {job.goal[:40]}")
    return 0


def _cmd_jobs_show(args: argparse.Namespace) -> int:
    """Show job details."""
    from core.store.jobs import get_job_store
    store = get_job_store()
    job = store.get(args.job_id)
    if not job:
        print_err(f"Job not found: {args.job_id}")
        return 1
    print(json.dumps(job.to_dict(), indent=2))
    result = store.get_result(args.job_id)
    if result:
        print_info("Result:")
        print(json.dumps(result.to_dict(), indent=2))
    return 0


def _cmd_jobs_log(args: argparse.Namespace) -> int:
    """Show job event log."""
    from core.store.jobs import get_job_store
    store = get_job_store()
    for event in store.get_events(args.job_id):
        print(f"[{event.timestamp}] {event.kind}: {json.dumps(event.data)[:200]}")
    return 0


def _cmd_presence_status(args: argparse.Namespace) -> int:
    """Show presence status."""
    from core.store.presence import get_presence
    presence = get_presence()
    print(json.dumps(presence.to_dict(), indent=2))
    return 0


def _cmd_presence_pause(args: argparse.Namespace) -> int:
    """Pause agent."""
    from core.store.presence import pause
    presence = pause(reason=args.reason)
    print_ok(f"Agent paused: {presence.state}")
    return 0


def _cmd_presence_resume(args: argparse.Namespace) -> int:
    """Resume agent."""
    from core.store.presence import resume
    presence = resume(reason=args.reason)
    print_ok(f"Agent resumed: {presence.state}")
    return 0


def _cmd_approve(args: argparse.Namespace) -> int:
    """Handle pending decisions."""
    from core.policy.notifications import get_decision_service

    service = get_decision_service()

    if args.action == "list":
        pending = service.list_pending()
        for d in pending:
            print(f"[{d.id}] {d.kind}: {d.title}")
            print(f"    {d.summary}")
            # Who asked, and how far that run was allowed to go — the ladder is meaningless
            # if an approval cannot be read back as one actor's decision.
            print(f"    asked by {d.actor} · {d.grant_label()}")
        return 0

    if not args.decision_id:
        print_err("decision_id required for allow/block")
        return 1

    if args.action == "allow":
        result = service.allow(args.decision_id)
    else:
        result = service.block(args.decision_id)

    if result:
        print_ok(f"Decision {args.decision_id}: {result.result}")
    else:
        print_err(f"Decision not found: {args.decision_id}")
        return 1
    return 0


def _cmd_maintenance_run(args: argparse.Namespace) -> int:
    """Apply retention to jobs, audit log, and decided approvals."""
    from core.catalogs.maintenance import run_retention

    stats = run_retention()
    if getattr(args, "json", False):
        print(json.dumps(stats, indent=2))
        return 0
    print_ok(
        f"Retention: {stats['jobs_removed']} job(s) removed, "
        f"{stats['audit_lines_dropped']} audit line(s) dropped, "
        f"{stats['approvals_removed']} approval(s) removed"
    )
    return 0


def _permissions_show_repo_file() -> dict[str, object] | None:
    """What the active repository lowered its own ladder to, or None when no repo is in scope.

    Read for display, and read the way the ladder reads it — out of ``HEAD``, not out of the
    working tree — so this line and the refusal a run actually hits cannot disagree.
    """
    from core.policy.permissions import REPO_CEILING_PATH, read_repo_ceiling
    from core.store.preferences import get_active_workspace_id
    from core.store.workspaces import get_workspace

    wid = get_active_workspace_id()
    ws = get_workspace(wid) if wid else None
    if ws is None:
        return None
    root = Path(str(ws.path)).expanduser()
    if not (root / ".git").exists():
        return None
    payload = read_repo_ceiling(root).as_dict()
    payload["workspace"] = wid
    payload["path"] = REPO_CEILING_PATH
    return payload


def _cmd_permissions_show(args: argparse.Namespace) -> int:
    """Show the permission ladder as this host sees it right now."""
    import os

    from core.runtime.agent import resolve_run_grant
    from core.policy.permissions import (
        DEFAULT_REPO_CEILING,
        ENV_REPO_CEILING,
        PROTECTED_BRANCHES,
        REPO_CEILING_PATH,
        REPO_STEPS,
        SYSTEM_STEPS,
        current_confirm,
        current_grant,
        invoker_role,
        system_ceiling,
    )

    settings = Settings.from_env()
    repo_ceiling = (os.environ.get(ENV_REPO_CEILING) or "").strip() or DEFAULT_REPO_CEILING
    system_ceiling_step = system_ceiling(settings.writes_enabled, settings.allow_rebuild)
    # The wrapper's AGENT_CONFIRM is the host's declaration: what this process would answer a
    # prompt with, and what a schedule unit's own confirm may only narrow.
    host_confirm = current_confirm()
    grant, violations = resolve_run_grant(settings, getattr(args, "grant", None))
    active = current_grant()
    repo_file = _permissions_show_repo_file()
    from core.policy import budgets
    from core.scheduling import chain_guard, poll_guard

    budget = budgets.summary()
    poll = poll_guard.display()
    chain = chain_guard.display()
    payload = {
        "invokerRole": invoker_role(),
        "ceiling": {"repo": repo_ceiling, "system": system_ceiling_step},
        "confirm": host_confirm,
        "effective": grant.as_dict() if grant else {"repo": repo_ceiling, "system": system_ceiling_step},
        "activeRunGrant": active.as_dict() if active else None,
        "repoFile": repo_file,
        "ladder": {"repo": list(REPO_STEPS), "system": list(SYSTEM_STEPS)},
        "protectedBranches": list(PROTECTED_BRANCHES),
        "floor": [
            "force-push (flag, +refspec, or --push-option force)",
            "hook bypass (--no-verify, --no-gpg-sign, -c commit.gpgsign=…)",
            "protected branches for direct pushes",
            "secret paths are never staged, and nothing stages blindly: commits take a pathset",
            f"{REPO_CEILING_PATH} is never staged: a repository may lower its ladder, a run may not raise it",
        ],
        "budget": budget,
        "poll": poll,
        "chain": chain,
        "violations": violations,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
        return 0 if not violations else 1

    print_ok(f"Invoker role: {payload['invokerRole']}")
    print_info(f"Host ceiling:  repo={repo_ceiling} system={system_ceiling_step}")
    print_info(f"Confirm:       {host_confirm}")
    print_info(
        "This run:      "
        + (
            f"repo={grant.repo} system={grant.system} actor={grant.actor}"
            if grant is not None
            else "no grant requested — host config decides"
        )
    )
    if repo_file is None:
        print_info(f"Repo file:     no workspace in scope, so {REPO_CEILING_PATH} was not read")
    elif repo_file["code"]:
        print_err(f"Repo file:     {repo_file['code']} — {repo_file['reason']}")
    elif repo_file["ceiling"]:
        print_info(
            f"Repo file:     {repo_file['ceiling']} in {repo_file['workspace']} — "
            "this repository runs below its host ceiling"
        )
    else:
        print_info(f"Repo file:     {REPO_CEILING_PATH} not committed — the host ceiling decides")
    print_info(f"Ladder repo:   {' > '.join(REPO_STEPS)}")
    print_info(f"Ladder system: {' > '.join(SYSTEM_STEPS)}")
    print_info(f"Protected:     {', '.join(PROTECTED_BRANCHES)}")
    print_info("Never allowed: " + "; ".join(payload["floor"]))
    limits = ", ".join(f"{name}={cap}" for name, cap in budget["limits"].items()) or "no caps"
    print_info(f"Budget:        {limits}{'' if budget['applies'] else ' (not in force — no grant)'}")
    print_info(f"Budget today:  {json.dumps(budget['today'], sort_keys=True)}")
    if poll["applies"]:
        print_info(
            f"Poll:          {poll['schedule']} watching {', '.join(poll['watch']) or 'nothing'}"
            + (f" — last acted {poll['lastActedAt']}" if poll["lastActedAt"] else " — no baseline yet")
        )
    if chain["applies"]:
        print_info(
            f"Chain:         {chain['schedule']} waits on {chain['after']}"
            + (
                f" — last ended {chain['upstreamStatus']} at {chain['upstreamAt']}"
                if chain["upstreamStatus"]
                else " — no outcome recorded yet"
            )
            + (f", acted on it {chain['actedAt']}" if chain["actedAt"] else "")
        )
    for line in violations:
        print_err(line)
    if violations:
        print_err("Grant refused — raise the host option or lower the grant.")
        return 1
    return 0


def _cmd_chain_release(args: argparse.Namespace) -> int:
    """Decide whether a schedule that just ended may wake the schedules chained after it.

    Called from the upstream unit's ``ExecStartPost`` — never by the agent, which is why the wake
    list lives in the unit and not here. Exit 0 means "wake", 1 means "hold": the generated unit
    script turns that into ``systemctl start`` or a journal line, so the answer is auditable
    without a shell in the run being able to start anything itself.
    """
    from core.scheduling.chain_guard import release_decision

    decision = release_decision(getattr(args, "schedule", ""))
    if getattr(args, "json", False):
        print(json.dumps({"wake": decision.allowed, "code": decision.code, "reason": decision.reason}, indent=2))
        return 0 if decision.allowed else 1
    if decision.allowed:
        print_ok(f"Chain release: {decision.reason} — waking what declared after = {args.schedule}")
        return 0
    print_info(f"Chain held: {decision.reason}")
    if decision.hint:
        print_info(decision.hint)
    return 1


def _cmd_knowledge_sync(args: argparse.Namespace) -> int:
    """Sync knowledge overlay."""
    from core.store.paths import knowledge_overlay_dir

    overlay = knowledge_overlay_dir()
    print_info(f"Knowledge overlay directory: {overlay}")

    if args.note:
        note_file = overlay / "user-notes.md"
        with note_file.open("a", encoding="utf-8") as f:
            f.write(f"\n- {args.note}\n")
        print_ok(f"Added note to {note_file}")

    return 0


def _cmd_export_session(args: argparse.Namespace) -> int:
    """Export session to markdown."""
    from core.render.export_transcript import export_session_markdown, export_to_file

    content = export_session_markdown(args.session_id, redact=not args.no_redact)

    if args.output:
        path = export_to_file(content, args.output)
        print_ok(f"Exported to {path}")
    else:
        print(content)
    return 0


def _cmd_export_job(args: argparse.Namespace) -> int:
    """Export job to markdown."""
    from core.render.export_transcript import export_job_markdown, export_to_file

    content = export_job_markdown(args.job_id, redact=not args.no_redact)

    if args.output:
        path = export_to_file(content, args.output)
        print_ok(f"Exported to {path}")
    else:
        print(content)
    return 0


def _cmd_eval_run(args: argparse.Namespace) -> int:
    """Run evaluation harness."""
    from core.catalogs.eval_harness import EvalHarness, load_eval_cases

    settings = Settings.from_env(client_mode="chat")
    harness = EvalHarness(settings)

    cases_path = Path(args.cases) if args.cases else None
    cases = load_eval_cases(cases_path)

    if not cases:
        print_err("No evaluation cases found")
        return 1

    print_info(f"Running {len(cases)} evaluation cases...")

    def on_result(result):
        status = "PASS" if result.passed else "FAIL"
        print_info(f"[{status}] {result.case_name} ({result.duration_ms:.0f}ms)")
        if not result.passed:
            for detail in result.details:
                print(f"       {detail}")
            if result.error:
                print_err(result.error)

    report = harness.run_all(cases, on_result=on_result)

    print_ok(f"Results: {report.passed}/{report.total} passed, {report.failed} failed")

    if args.output:
        Path(args.output).write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        print_ok(f"Report written to {args.output}")

    return 0 if report.failed == 0 else 1


def _cmd_serve_openapi(args: argparse.Namespace) -> int:
    """Start minimal OpenAPI HTTP server."""
    import http.server
    import socketserver
    import os

    port = args.port
    token = args.token or os.environ.get("NCC_ASSISTANT_HTTP_TOKEN", "")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            if token and self.headers.get("Authorization") != f"Bearer {token}":
                self.send_error(401, "Unauthorized")
                return

            if self.path == "/health":
                self.send_response(200)
                self.send_header("Content-type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status": "ok"}')
            elif self.path == "/tools":
                self.send_response(200)
                self.send_header("Content-type", "application/json")
                self.end_headers()
                from core.runtime.registry import get_registry
                registry = get_registry()
                tools = [{"name": t.name, "description": t.description} for t in registry.list_enabled()]
                self.wfile.write(json.dumps(tools).encode())
            else:
                self.send_error(404, "Not Found")

    print_info(f"Starting HTTP server on localhost:{port}")
    print_info("Endpoints: /health, /tools")
    if token:
        print_info("Token authentication enabled")

    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print_info("Shutting down")
    return 0


def _cmd_tray(args: argparse.Namespace) -> int:
    """Start system tray application."""
    from tray.daemon import run_tray

    return run_tray()


def _cmd_watchdog(args: argparse.Namespace) -> int:
    from core.scheduling.watchdogs import fire_event, list_watchdogs

    if args.watchdog_cmd == "list":
        for w in list_watchdogs():
            print(f"{'[on]' if w.enable else '[off]'} {w.id} event={w.event} cooldown={w.cooldown_sec}")
        return 0
    if args.watchdog_cmd == "fire":
        result = fire_event(args.event, force=bool(args.force))
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1
    print_err("Usage: ncc ai watchdog list|fire EVENT")
    return 1


def _cmd_probe_disk(args: argparse.Namespace) -> int:
    from core.policy.notifications import notify_schedule_start
    from core.scheduling.probes import run_disk_probe_and_maybe_escalate, run_disk_nix_probe

    notify_schedule_start(f"disk probe ({args.threshold}%)")
    if args.escalate or args.force:
        result = run_disk_probe_and_maybe_escalate(
            threshold_pct=float(args.threshold),
            escalate=True,
            force=bool(args.force),
            workflow=getattr(args, "workflow", None) or getattr(args, "playbook", None),
        )
    else:
        probe = run_disk_nix_probe(threshold_pct=float(args.threshold))
        result = {"ok": probe.ok, "probe": probe.to_dict(), "escalated": False}
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok", True) else 1


def _cmd_rollback(args: argparse.Namespace) -> int:
    settings = with_cached_credentials(Settings.from_env(client_mode="chat"))
    runtime = ToolRuntime(settings)
    print(json.dumps({
        "backups": runtime.list_config_backups(int(args.limit)),
        "generations": runtime.list_boot_generations(int(args.limit)),
        "hint": "sudo nixos-rebuild switch --rollback",
    }, indent=2))
    return 0


def _cmd_export_latest(args: argparse.Namespace) -> int:
    from core.render.export_transcript import export_latest

    path = export_latest(kind=args.kind)
    print(path)
    return 0


def _cmd_red_team(args: argparse.Namespace) -> int:
    from core.policy.red_team import run_red_team_checks

    settings = with_cached_credentials(Settings.from_env(client_mode="chat"))
    runtime = ToolRuntime(settings, dry_run=True)
    report = run_red_team_checks(runtime)
    payload = report.to_dict() if hasattr(report, "to_dict") else report
    print(json.dumps(payload, indent=2))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


def _cmd_secrets(args: argparse.Namespace) -> int:
    from core.store.secrets import delete_secret, list_secrets, set_secret

    cmd = args.secrets_cmd
    if cmd == "list":
        items = [s.to_public_dict() for s in list_secrets()]
        if args.json:
            print(json.dumps(items, indent=2))
        else:
            if not items:
                print_info("(no secrets)")
            for s in items:
                print(f"{s['name']:24} {s.get('label') or ''}  updated={s.get('updated') or '-'}")
        return 0
    if cmd == "set":
        value = args.value
        if not value:
            if not sys.stdin.isatty():
                print_err("Pass --value or run on a TTY to prompt.")
                return 2
            value = getpass(f"Value for secret {args.name}: ").strip()
        try:
            meta = set_secret(args.name, value, label=args.label)
        except ValueError as exc:
            print_err(str(exc))
            return 2
        print_ok(f"Saved secret {meta.name} (value not printed)")
        return 0
    if cmd == "delete":
        if delete_secret(args.name):
            print_ok(f"Deleted secret {args.name}")
            return 0
        print_err(f"Secret not found: {args.name}")
        return 1
    print_err("Usage: ncc ai secrets list|set|delete")
    return 1


def _cmd_workspaces(args: argparse.Namespace) -> int:
    from core.store.workspaces import (
        delete_workspace,
        get_workspace,
        list_workspaces,
        set_workspace_domains,
        upsert_workspace,
    )

    cmd = args.workspaces_cmd
    if cmd == "list":
        items = [w.to_dict() for w in list_workspaces()]
        if args.json:
            print(json.dumps(items, indent=2))
        else:
            if not items:
                print_info("(no workspaces)")
            for w in items:
                gh = f"  github:{w['github']}" if w.get("github") else ""
                doms = w.get("domains") or []
                dd = f"  domains:{','.join(doms)}" if doms else ""
                print(f"{w['id']:16} {w['path']}{gh}{dd}")
        return 0
    if cmd == "add":
        try:
            ws = upsert_workspace(
                args.id,
                args.path,
                label=args.label,
                github=args.github,
            )
        except ValueError as exc:
            print_err(str(exc))
            return 2
        print_ok(f"Workspace {ws.id} → {ws.path}")
        return 0
    if cmd == "delete":
        if delete_workspace(args.id):
            print_ok(f"Deleted workspace {args.id}")
            return 0
        print_err(f"Workspace not found: {args.id}")
        return 1
    if cmd == "domains":
        wid = getattr(args, "id", None)
        if not wid:
            print_err("Usage: ncc ai workspaces domains --id WS [--set a.com,b.com]")
            return 1
        set_raw = getattr(args, "set", None)
        if set_raw is not None:
            try:
                domains = [x.strip() for x in str(set_raw).split(",") if x.strip()]
                ws = set_workspace_domains(str(wid), domains)
            except ValueError as exc:
                print_err(str(exc))
                return 2
            print_ok(f"{ws.id} domains={ws.domains or '(none)'}")
            return 0
        ws = get_workspace(str(wid))
        if ws is None:
            print_err(f"Workspace not found: {wid}")
            return 1
        if getattr(args, "json", False):
            print(json.dumps({"id": ws.id, "domains": ws.domains}, indent=2))
        else:
            print_info(f"{ws.id} domains={ws.domains or '(none)'}")
        return 0
    print_err("Usage: ncc ai workspaces list|add|delete|domains")
    return 1


def _cmd_site_check(args: argparse.Namespace) -> int:
    """Website-check wave (TLS/headers/SEO/externals). Called from main() site-check."""
    from core.workflows.site_check import (
        check_url,
        format_site_check_brief,
        load_site_check_latest,
        run_site_check_wave,
    )

    cmd = getattr(args, "site_check_cmd", None)
    if cmd == "run":
        wid = getattr(args, "workspace", None)
        result = run_site_check_wave(
            workspace_ids=[str(wid)] if wid else None,
        )
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print(format_site_check_brief(result))
        return 0 if result.get("ok") else 1
    if cmd == "show":
        payload = load_site_check_latest()
        if payload is None:
            print_err("No site-check results — run: ncc ai site-check run")
            return 1
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(format_site_check_brief(payload))
        return 0
    if cmd == "check":
        url = getattr(args, "url", None)
        if not url:
            print_err("Usage: ncc ai site-check check URL")
            return 1
        try:
            result = check_url(str(url))
        except ValueError as exc:
            print_err(str(exc))
            return 2
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            findings = result.get("findings") or []
            print_ok(
                f"{result.get('host')} · {result.get('status')} · "
                f"headers {((result.get('securityHeaders') or {}).get('score'))} · "
                f"{'ok' if not findings else str(len(findings)) + ' issue(s)'}"
            )
            for f in findings:
                print(f"  - {f}")
        return 0 if result.get("ok") else 1
    print_err("Usage: ncc ai site-check run|show|check URL")
    return 1


def _cmd_templates(args: argparse.Namespace) -> int:
    from core.catalogs.agent_templates import (
        get_agent_template,
        instantiate,
        list_agent_templates,
        list_instances,
        run_instance,
        template_badges,
    )

    cmd = args.templates_cmd
    if cmd == "list":
        rows = []
        for t in list_agent_templates():
            badges = [b["label"] for b in template_badges(t)]
            rows.append(
                {
                    "id": t.id,
                    "title": t.title,
                    "category": t.category,
                    "tier": t.tier,
                    "badges": badges,
                }
            )
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                badge = f"  [{', '.join(r['badges'])}]" if r["badges"] else ""
                print(f"{r['id']:28} {r['tier']:7} {r['title']}{badge}")
        return 0
    if cmd == "show":
        t = get_agent_template(args.id)
        if not t:
            print_err(f"Unknown template: {args.id}")
            return 1
        payload = t.to_dict()
        payload["badges"] = template_badges(t)
        print(json.dumps(payload, indent=2))
        return 0
    if cmd == "instantiate":
        try:
            params = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print_err(f"Cannot read params: {exc}")
            return 2
        if not isinstance(params, dict):
            print_err("Params file must be a JSON object")
            return 2
        result = instantiate(
            args.id,
            params,
            instance_id=args.instance_id,
            title=args.title,
            enable_schedule=bool(args.schedule),
        )
        print(json.dumps({k: v for k, v in result.items() if k != "goal"} | {"goal_preview": (result.get("goal") or "")[:400]}, indent=2))
        return 0 if result.get("ok") else 1
    if cmd == "run":
        from core.runtime.capacity import CapacityError

        try:
            for event in run_instance(args.instance_id, dry_run=bool(args.dry_run) or None):
                kind = event.get("kind")
                if kind in ("job_started", "step", "agent_finish", "error", "budget"):
                    print_info(f"{kind}: {json.dumps({k: v for k, v in event.items() if k != 'kind'}, default=str)[:300]}")
        except CapacityError as exc:
            print_err(str(exc))
            return 1
        except ValueError as exc:
            print_err(str(exc))
            return 1
        return 0
    if cmd == "instances":
        items = [i.to_dict() for i in list_instances()]
        if args.json:
            print(json.dumps(items, indent=2))
        else:
            if not items:
                print_info("(no instances)")
            for i in items:
                print(f"{i['id']:32} {i['templateId']:24} {i['title']}")
        return 0
    print_err("Usage: ncc ai templates list|show|instantiate|run|instances")
    return 1


def _cmd_workflows(args: argparse.Namespace) -> int:
    from core.workflows.workflows import (
        add_roadmap_item,
        add_task,
        complete_task,
        list_roadmap,
        list_tasks,
        load_daily,
        refresh_github_digest,
        update_roadmap_item,
        update_task,
    )

    cmd = args.workflows_cmd
    if cmd == "show":
        print(json.dumps(load_daily(), indent=2))
        return 0
    if cmd == "refresh":
        data = refresh_github_digest()
        print_ok(
            f"Digest updated: {len(data.get('issues') or [])} issues, "
            f"{len(data.get('pullRequests') or [])} PRs"
        )
        return 0
    if cmd == "tasks":
        sub = args.workflows_tasks_cmd
        if sub == "list":
            items = list_tasks()
            if getattr(args, "json", False):
                print(json.dumps(items, indent=2))
            else:
                for t in items:
                    print(
                        f"{t.get('id')}  [{t.get('priority')}] {t.get('status'):5}  "
                        f"{t.get('title')}"
                    )
            return 0
        if sub == "add":
            t = add_task(
                args.title,
                priority=args.priority or "p1",
                status=args.status or "todo",
            )
            print_ok(f"Task {t['id']}: {t['title']}")
            return 0
        if sub == "complete":
            t = complete_task(args.id)
            if not t:
                print_err(f"Task not found: {args.id}")
                return 1
            print_ok(f"Completed {t['id']}")
            return 0
        if sub == "update":
            fields: dict = {}
            if args.title:
                fields["title"] = args.title
            if args.status:
                fields["status"] = args.status
            if args.priority:
                fields["priority"] = args.priority
            t = update_task(args.id, **fields)
            if not t:
                print_err(f"Task not found: {args.id}")
                return 1
            print_ok(f"Updated {t['id']}")
            return 0
        print_err("Usage: ncc ai workflows tasks list|add|complete|update")
        return 1
    if cmd == "roadmap":
        sub = args.workflows_roadmap_cmd
        if sub == "list":
            items = list_roadmap()
            if getattr(args, "json", False):
                print(json.dumps(items, indent=2))
            else:
                for r in items:
                    print(f"{r.get('id')}  [{r.get('horizon')}] {r.get('title')}")
            return 0
        if sub == "add":
            r = add_roadmap_item(args.title, horizon=args.horizon or "now")
            print_ok(f"Roadmap {r['id']}: {r['title']}")
            return 0
        if sub == "update":
            fields = {}
            if args.title:
                fields["title"] = args.title
            if args.horizon:
                fields["horizon"] = args.horizon
            r = update_roadmap_item(args.id, **fields)
            if not r:
                print_err(f"Roadmap item not found: {args.id}")
                return 1
            print_ok(f"Updated {r['id']}")
            return 0
        print_err("Usage: ncc ai workflows roadmap list|add|update")
        return 1
    print_err("Usage: ncc ai workflows show|refresh|tasks|roadmap")
    return 1


def _cmd_focus(args: argparse.Namespace) -> int:
    from plugins.doomscroll.watchdog import snooze, status, tick

    cmd = args.focus_cmd
    if cmd == "status":
        print(json.dumps(status(), indent=2))
        return 0
    if cmd == "tick":
        print(json.dumps(tick(), indent=2))
        return 0
    if cmd == "snooze":
        mins = int(getattr(args, "minutes", 30) or 30)
        print(json.dumps(snooze(mins), indent=2))
        print_ok(f"Snoozed {mins} min")
        return 0
    print_err("Usage: ncc ai focus status|tick|snooze")
    return 1


def _cmd_context(args: argparse.Namespace) -> int:
    """Observe or compact the context window of a saved chat session."""
    from core.runtime.history import list_sessions, load_session
    from core.runtime.session import ChatSession

    session_id = getattr(args, "session", None)
    if session_id:
        data = load_session(session_id)
        if not data:
            print_err(f"no such session: {session_id}")
            return 1
    else:
        latest = list_sessions(1)
        if not latest:
            print_err("no saved chat sessions")
            return 1
        data = load_session(latest[0]["id"])
        if not data:
            print_err("latest session vanished")
            return 1

    session = ChatSession.create(
        Settings.from_env(client_mode="chat"),
        interactive_auth=False,
        messages=list(data.get("messages") or []),
        session_id=str(data.get("id") or ""),
        title=data.get("title"),
        refresh_models=False,
    )

    if getattr(args, "context_cmd", None) == "compact":
        events = list(session.compact_now(getattr(args, "keep", None)))
        final = events[-1] if events else {}
        if getattr(args, "json", False):
            print(json.dumps(final, indent=2, ensure_ascii=False))
        elif final.get("compacted"):
            print_ok(f"Compacted — ~{final.get('saved', 0):,} tokens freed")
        else:
            print_err("Compaction did not change the session")
            return 1
        return 0

    report = {
        **session.context_report(),
        "session": session.session_id,
        "title": session.title,
    }
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    print_ok(
        f"{report['used']:,}/{report['window']:,} tokens ({report['percent']}%) "
        f"— window via {report['window_source']}, measured by {report['basis']}"
    )
    print_info(
        f"compacts at {report['threshold']:,} ({report['threshold_percent']}%), "
        f"{'auto' if report['auto'] else 'manual only'}, "
        f"{report['compactions']} compaction(s)"
    )
    print_info(
        f"session {report['session']} — {report['title']} "
        f"({report['messages']} messages)"
    )
    return 0


def _cmd_workflow(args: argparse.Namespace) -> int:
    from core.workflows.workflow_execute import (
        bump_version,
        commit_all,
        ensure_branch,
        execute_status,
        merge_pull_request,
        open_pull_request,
        resume_status,
        task_finish,
        task_start,
        validate_workspace,
    )
    from core.workflows.workspace_lifecycle import (
        fleet_lifecycle,
        format_fleet_text,
        format_lifecycle_text,
        lifecycle_report,
    )
    from core.workflows.workspace_workflow import (
        audit_workspace,
        dump_audit_json,
        format_audit_text,
        next_open_task,
        plan_from_audit,
        task_gap_id,
        workflow_status,
    )

    cmd = args.workflow_cmd
    wid = getattr(args, "workspace", None) or None
    try:
        if cmd == "audit":
            report = audit_workspace(wid)
            if getattr(args, "json", False):
                print(dump_audit_json(report))
            else:
                print(format_audit_text(report))
            return 0
        if cmd == "lifecycle":
            if getattr(args, "all", False):
                fleet = fleet_lifecycle(
                    active_days=int(getattr(args, "active_days", 14) or 14),
                    once_days=int(getattr(args, "once_days", 90) or 90),
                    archive_days=int(getattr(args, "archive_days", 180) or 180),
                )
                if getattr(args, "json", False):
                    print(json.dumps(fleet, indent=2, ensure_ascii=False))
                else:
                    print(format_fleet_text(fleet))
                return 0
            rep = lifecycle_report(
                wid,
                active_days=int(getattr(args, "active_days", 14) or 14),
                once_days=int(getattr(args, "once_days", 90) or 90),
                archive_days=int(getattr(args, "archive_days", 180) or 180),
            )
            if getattr(args, "json", False):
                print(json.dumps(rep, indent=2, ensure_ascii=False))
            else:
                print(format_lifecycle_text(rep))
            return 0
        if cmd == "fleet":
            fleet = fleet_lifecycle(
                active_days=int(getattr(args, "active_days", 14) or 14),
                once_days=int(getattr(args, "once_days", 90) or 90),
                archive_days=int(getattr(args, "archive_days", 180) or 180),
            )
            if getattr(args, "json", False):
                print(json.dumps(fleet, indent=2, ensure_ascii=False))
            else:
                print(format_fleet_text(fleet))
            return 0
        if cmd == "plan":
            result = plan_from_audit(
                wid, create_roadmap=not getattr(args, "no_roadmap", False)
            )
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print_ok(
                    f"Workspace {result['workspace_id']}: "
                    f"+{len(result.get('created_tasks') or [])} tasks, "
                    f"skipped {len(result.get('skipped_gaps') or [])} gaps"
                )
                for t in result.get("created_tasks") or []:
                    print(
                        f"  {t.get('id')}  [{t.get('priority')}] {t.get('title')}"
                    )
            return 0
        if cmd == "status":
            st = workflow_status(wid)
            ex = execute_status(wid)
            payload = {**st, "execute": ex}
            if getattr(args, "json", False):
                print(json.dumps(payload, indent=2, ensure_ascii=False))
            else:
                print(
                    f"{st['workspace_id']}  gaps={st['missing_count']}  "
                    f"open_tasks={st['open_tasks']}  "
                    f"branch={ex.get('branch')}  dirty={ex.get('dirty')}"
                )
                if st.get("missing"):
                    print("  missing: " + ", ".join(st["missing"]))
                nxt = st.get("next")
                if nxt:
                    print(
                        f"  next: [{nxt.get('priority')}] {nxt.get('gap')}  "
                        f"{nxt.get('title')}"
                    )
                for t in st.get("tasks") or []:
                    print(
                        f"  [{t.get('priority')}] {t.get('status')}  "
                        f"{t.get('gap') or '—'}  {t.get('title')}"
                    )
                if ex.get("pr_url"):
                    print(f"  pr: {ex['pr_url']}")
            return 0
        if cmd == "next":
            nxt = next_open_task(wid)
            payload = {
                "ok": bool(nxt),
                "workspace_id": resolve_wid(wid),
                "task": (
                    {
                        "id": nxt.get("id"),
                        "title": nxt.get("title"),
                        "status": nxt.get("status"),
                        "priority": nxt.get("priority"),
                        "gap": task_gap_id(nxt),
                        "links": list(nxt.get("links") or []),
                    }
                    if nxt
                    else None
                ),
            }
            if getattr(args, "json", False):
                print(json.dumps(payload, indent=2, ensure_ascii=False))
            elif nxt:
                print_ok(
                    f"next [{nxt.get('priority')}] {task_gap_id(nxt)}  "
                    f"{nxt.get('id')}  {nxt.get('title')}"
                )
            else:
                print_info("No open p0/p1 tasks")
            return 0
        if cmd == "resume":
            result = resume_status(wid)
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print_ok(str(result.get("hint") or "resume"))
                cur = result.get("current_task")
                if cur:
                    print(
                        f"  current: {cur.get('id')} [{cur.get('gap')}] "
                        f"branch={cur.get('branch')}"
                    )
                nxt = result.get("next")
                if nxt:
                    print(
                        f"  next: {nxt.get('id')} [{nxt.get('gap')}] "
                        f"{nxt.get('title')}"
                    )
            return 0
        if cmd == "task-start":
            result = task_start(
                wid,
                task_id=getattr(args, "task", None) or None,
                allow_dirty=bool(getattr(args, "allow_dirty", False)),
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        if cmd == "task-finish":
            result = task_finish(
                wid,
                task_id=getattr(args, "task", None) or None,
                message=getattr(args, "message", "") or "",
                title=getattr(args, "title", "") or "",
                body=getattr(args, "body", "") or "",
                skip_rebase=bool(getattr(args, "skip_rebase", False)),
                draft=bool(getattr(args, "draft", False)),
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        if cmd == "branch":
            result = ensure_branch(
                wid,
                branch=getattr(args, "name", None) or None,
                prefix=getattr(args, "prefix", None) or "work",
                task_id=getattr(args, "task", None) or None,
                from_default=bool(getattr(args, "from_default", False)),
                allow_dirty=bool(getattr(args, "allow_dirty", False)),
            )
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, ensure_ascii=False))
            elif result.get("ok"):
                print_ok(
                    f"branch {result.get('branch')} "
                    f"({'existing' if result.get('already') else 'created'})"
                )
            else:
                print_err(str(result.get("error") or "branch failed"))
            return 0 if result.get("ok") else 1
        if cmd == "validate":
            result = validate_workspace(wid)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        if cmd == "commit":
            result = commit_all(
                wid,
                message=getattr(args, "message", "") or "",
                paths=getattr(args, "paths", None),
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        if cmd == "pr":
            result = open_pull_request(
                wid,
                title=getattr(args, "title", "") or "ncc workflow updates",
                body=getattr(args, "body", "") or "",
                draft=bool(getattr(args, "draft", False)),
                require_clean_validate=bool(
                    getattr(args, "require_validate", False)
                ),
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        if cmd == "merge":
            result = merge_pull_request(
                wid,
                pr=getattr(args, "pr", None) or None,
                confirm=getattr(args, "confirm", "") or "",
                strategy=getattr(args, "strategy", None) or "squash",
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        if cmd == "bump":
            result = bump_version(
                wid,
                confirm=getattr(args, "confirm", "") or "",
                part=getattr(args, "part", None) or "patch",
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
    except (ValueError, RuntimeError) as exc:
        print_err(str(exc))
        return 1
    print_err(
        "Usage: ncc ai workflow audit|lifecycle|fleet|plan|status|next|resume|"
        "task-start|task-finish|branch|validate|commit|pr|merge|bump"
    )
    return 1


def _cmd_github_agent(args: argparse.Namespace) -> int:
    """GitHub Agent: analyze / show / rights / arm|tick|status|pause|resume|act."""
    import json

    cmd = getattr(args, "github_agent_cmd", None)
    if cmd == "analyze":
        from core.workflows.github_agent import run_github_agent

        extract = not bool(getattr(args, "no_tasks", False))
        include = True if getattr(args, "include_archived", False) else None
        result = run_github_agent(extract_tasks=extract, include_archived=include)
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            snap = result.get("snapshot") or {}
            projects = snap.get("projects") or []
            print_ok(
                f"GitHub Agent job={result.get('job_id')} "
                f"projects={len(projects)} ok={result.get('ok')}"
            )
            for p in projects:
                gaps = [g for g in (p.get("gaps") or []) if not g.get("present")]
                nxt = p.get("nextTask") or {}
                nxt_title = (nxt.get("title") or "—")[:40]
                print(
                    f"  {p.get('workspaceId')} · {p.get('state')} · "
                    f"gaps {len(gaps)} · next: {nxt_title}"
                )
            for err in result.get("errors") or []:
                print_err(str(err))
        return 0 if result.get("ok") else 1

    if cmd == "show":
        from core.store.github_agent_snapshot import load_github_agent_snapshot

        snap = load_github_agent_snapshot()
        if snap is None:
            print_err("No snapshot — run: ncc ai github-agent analyze")
            return 1
        if getattr(args, "json", False):
            print(json.dumps(snap, indent=2, ensure_ascii=False))
        else:
            projects = snap.get("projects") or []
            print_info(
                f"GitHub Agent snapshot · updated {snap.get('updatedAt')} · "
                f"job {snap.get('jobId')} · {len(projects)} project(s)"
            )
            for p in projects:
                gaps = [g for g in (p.get("gaps") or []) if not g.get("present")]
                nxt = p.get("nextTask") or {}
                print(
                    f"  {p.get('workspaceId')} · {p.get('state')} · "
                    f"gaps {len(gaps)} · next: {(nxt.get('title') or '—')[:40]}"
                )
        return 0

    if cmd == "rights":
        from core.store.preferences import (
            get_github_agent_rights,
            set_github_agent_allow_processes,
            set_github_agent_allow_write,
            set_github_agent_allowlist,
            set_github_agent_autopilot,
            set_github_agent_confirm,
            set_github_agent_denylist,
            set_github_agent_dirty_policy,
            set_github_agent_include_archived,
            set_github_agent_max_per_tick,
        )

        rights_cmd = getattr(args, "github_agent_rights_cmd", None) or "show"
        if rights_cmd == "set":
            if getattr(args, "confirm", None):
                set_github_agent_confirm(str(args.confirm))
            if getattr(args, "allow_write", None) is not None:
                set_github_agent_allow_write(bool(args.allow_write))
            if getattr(args, "allow_processes", None) is not None:
                set_github_agent_allow_processes(bool(args.allow_processes))
            if getattr(args, "include_archived", None) is not None:
                set_github_agent_include_archived(bool(args.include_archived))
            if getattr(args, "autopilot", None):
                set_github_agent_autopilot(str(args.autopilot))
            if getattr(args, "dirty_policy", None):
                set_github_agent_dirty_policy(str(args.dirty_policy))
            if getattr(args, "max_per_tick", None) is not None:
                set_github_agent_max_per_tick(int(args.max_per_tick))
            if getattr(args, "allowlist", None) is not None:
                set_github_agent_allowlist(
                    [x.strip() for x in str(args.allowlist).split(",") if x.strip()]
                )
            if getattr(args, "denylist", None) is not None:
                set_github_agent_denylist(
                    [x.strip() for x in str(args.denylist).split(",") if x.strip()]
                )
        rights = get_github_agent_rights()
        if getattr(args, "json", False):
            print(json.dumps(rights, indent=2, ensure_ascii=False))
        else:
            print_info(
                f"confirm={rights['confirm']} allowWrite={rights['allowWrite']} "
                f"autopilot={rights['autopilot']} dirty={rights['dirtyPolicy']} "
                f"maxPerTick={rights['maxPerTick']} "
                f"allow={rights['allowlist'] or 'ALL'} deny={rights['denylist']}"
            )
        return 0

    if cmd in ("arm", "tick", "status", "pause", "resume", "act"):
        from core.workflows.github_agent_act import (
            act_campaign,
            arm_campaign,
            campaign_status,
            pause_campaign,
            resume_campaign,
            tick_campaign,
        )

        if cmd == "status":
            result = campaign_status()
        elif cmd == "arm":
            result = arm_campaign()
        elif cmd == "tick":
            max_n = getattr(args, "max", None)
            result = tick_campaign(
                max_items=int(max_n) if max_n is not None else None,
                unattended=not bool(getattr(args, "interactive", False)),
            )
        elif cmd == "pause":
            result = pause_campaign()
        elif cmd == "resume":
            result = resume_campaign()
        else:
            result = act_campaign(
                analyze_first=bool(getattr(args, "analyze", False)),
                unattended=not bool(getattr(args, "interactive", False)),
            )
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
        else:
            camp = result.get("campaign") or (result.get("tick") or {}).get("campaign")
            if camp is None and isinstance(result.get("arm"), dict):
                camp = (result.get("arm") or {}).get("campaign")
            st = (camp or {}).get("status") if isinstance(camp, dict) else result.get("status")
            q = len((camp or {}).get("queue") or []) if isinstance(camp, dict) else result.get("queueLen")
            print_ok(f"GitHub Agent campaign status={st} queue={q}")
            if not result.get("ok", True) and result.get("error"):
                print_err(str(result.get("error")))
                return 1
        return 0 if result.get("ok", True) else 1

    print_err(
        "Usage: ncc ai github-agent analyze|show|rights|arm|tick|status|pause|resume|act"
    )
    return 1


def resolve_wid(workspace_id: str | None) -> str:
    from core.workflows.workspace_workflow import resolve_workspace_id

    return resolve_workspace_id(workspace_id)


def _cmd_mcp_install(args: argparse.Namespace) -> int:
    from core.catalogs.marketplace import install_template

    overrides: dict[str, str] = {}
    for item in args.secret or []:
        if "=" not in item:
            print_err(f"Expected ENV=secret_name, got: {item}")
            return 2
        env_key, secret_name = item.split("=", 1)
        overrides[env_key.strip()] = secret_name.strip()
    result = install_template(
        args.name,
        workspace_id=args.workspace,
        secret_overrides=overrides or None,
        install_as=args.install_as,
    )
    # Never dump secret values
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ncc ai",
        description="NCC AI Assistant - GUI chat, CLI, MCP tools, and agent mode",
    )
    sub = parser.add_subparsers(dest="command", required=False)

    sub.add_parser("gui", help="Graphical chat window (default)")
    chat_p = sub.add_parser("chat", help="Terminal chat (legacy)")
    chat_p.add_argument(
        "--max-rounds",
        type=int,
        default=None,
        help="Tool rounds per message (default: unlimited — set a positive int to cap)",
    )
    sub.add_parser("cli", help="Alias for terminal chat")
    sub.add_parser("mcp", help="Run MCP server on stdio")

    tool_p = sub.add_parser("tool", help="Invoke a single tool (debug/scripting)")
    tool_p.add_argument("name", help="Tool name")
    tool_p.add_argument("--args", default="{}", help="JSON object of tool arguments")

    tools_p = sub.add_parser("tools", help="List available tools")
    tools_p.add_argument("--json", action="store_true", help="Output as JSON")

    agent_p = sub.add_parser("agent", help="Agent mode commands")
    agent_sub = agent_p.add_subparsers(dest="agent_cmd")
    agent_run = agent_sub.add_parser("run", help="Run agent with a goal")
    agent_run.add_argument("--goal", "-g", help="Goal for the agent")
    agent_run.add_argument("--max-steps", "-s", type=int, help="Maximum steps")
    agent_run.add_argument("--dry-run", "-n", action="store_true", help="Dry run mode")
    agent_run.add_argument("--profile", "-p", help="Security profile")
    agent_run.add_argument(
        "--workflow",
        "--playbook",
        dest="workflow",
        help="Run from catalog workflow id (former --playbook)",
    )
    agent_run.add_argument(
        "--harness",
        choices=["native", "qwen", "dsh"],
        help="Force agent harness (default: settings / coding auto)",
    )
    agent_run.add_argument(
        "--grant",
        action="append",
        default=[],
        metavar="AXIS=STEP",
        help="Narrow this run, e.g. repo=pr or system=none (never widens the host ceiling)",
    )
    agent_run.add_argument(
        "--confirm",
        choices=["always", "writes", "never"],
        help="Ask policy for this run (never > writes > always as capability): "
        "may only ask more than the host, never less",
    )
    agent_run.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Full thinking/tool dumps (default: compact one-liners)",
    )

    harness_p = sub.add_parser("harness", help="Coding harness backends (native/qwen/dsh)")
    harness_sub = harness_p.add_subparsers(dest="harness_cmd")
    harness_sub.add_parser("status", help="Probe available harnesses")
    harness_probe = harness_sub.add_parser("probe", help="Probe one harness")
    harness_probe.add_argument("name", choices=["native", "qwen", "dsh"])

    voice_p = sub.add_parser("voice", help="Voice control (wake word → STT → agent → TTS)")
    voice_p.add_argument(
        "voice_args",
        nargs=argparse.REMAINDER,
        help="status | say TEXT | listen | transcribe",
    )

    jobs_p = sub.add_parser("jobs", help="Job management")
    jobs_sub = jobs_p.add_subparsers(dest="jobs_cmd")
    jobs_list = jobs_sub.add_parser("list", help="List jobs")
    jobs_list.add_argument("--limit", type=int, default=20)
    jobs_list.add_argument("--json", action="store_true")
    jobs_show = jobs_sub.add_parser("show", help="Show job details")
    jobs_show.add_argument("job_id", help="Job ID")
    jobs_log = jobs_sub.add_parser("log", help="Show job event log")
    jobs_log.add_argument("job_id", help="Job ID")

    maintenance_p = sub.add_parser(
        "maintenance", help="Retention for jobs, audit log, and approvals"
    )
    maintenance_sub = maintenance_p.add_subparsers(dest="maintenance_cmd")
    maintenance_run = maintenance_sub.add_parser("run", help="Apply retention now")
    maintenance_run.add_argument("--json", action="store_true")

    perms_p = sub.add_parser(
        "permissions", help="Permission ladder: effective rights for runs and schedules"
    )
    perms_sub = perms_p.add_subparsers(dest="permissions_cmd")
    perms_show = perms_sub.add_parser("show", help="Show ceiling, active grant, and the floor")
    perms_show.add_argument(
        "--grant",
        action="append",
        default=[],
        metavar="AXIS=STEP",
        help="Preview a run that asks for this grant instead of the current one",
    )
    perms_show.add_argument("--json", action="store_true")

    chain_p = sub.add_parser(
        "chain", help="Scheduled chains: what a completed schedule is allowed to wake"
    )
    chain_sub = chain_p.add_subparsers(dest="chain_cmd")
    chain_release = chain_sub.add_parser(
        "release", help="Decide whether the schedule that just ended may wake its dependents"
    )
    chain_release.add_argument(
        "--schedule",
        required=True,
        metavar="ID",
        help="The schedule whose unit just ended (its ExecStartPost passes its own name)",
    )
    chain_release.add_argument("--json", action="store_true")


    presence_p = sub.add_parser("presence", help="Presence management")
    presence_sub = presence_p.add_subparsers(dest="presence_cmd")
    presence_sub.add_parser("status", help="Show presence status")
    presence_pause = presence_sub.add_parser("pause", help="Pause agent")
    presence_pause.add_argument("--reason", "-r", help="Pause reason")
    presence_resume = presence_sub.add_parser("resume", help="Resume agent")
    presence_resume.add_argument("--reason", "-r", help="Resume reason")

    approve_p = sub.add_parser("approve", help="Handle pending approvals")
    approve_p.add_argument("action", choices=["list", "allow", "block"], help="Action")
    approve_p.add_argument("decision_id", nargs="?", help="Decision ID")

    knowledge_p = sub.add_parser("knowledge", help="Knowledge management")
    knowledge_sub = knowledge_p.add_subparsers(dest="knowledge_cmd")
    knowledge_sync = knowledge_sub.add_parser("sync", help="Sync knowledge overlay")
    knowledge_sync.add_argument("--note", help="Add a note to overlay")

    export_p = sub.add_parser("export", help="Export transcripts")
    export_sub = export_p.add_subparsers(dest="export_cmd")
    export_session = export_sub.add_parser("session", help="Export chat session")
    export_session.add_argument("session_id", help="Session ID")
    export_session.add_argument("--output", "-o", help="Output file path")
    export_session.add_argument("--no-redact", action="store_true")
    export_job = export_sub.add_parser("job", help="Export job transcript")
    export_job.add_argument("job_id", help="Job ID")
    export_job.add_argument("--output", "-o", help="Output file path")
    export_job.add_argument("--no-redact", action="store_true")
    export_latest = export_sub.add_parser("latest", help="Export latest session or job")
    export_latest.add_argument("--kind", choices=["session", "job"], default="session")

    eval_p = sub.add_parser("eval", help="Evaluation harness")
    eval_sub = eval_p.add_subparsers(dest="eval_cmd")
    eval_run = eval_sub.add_parser("run", help="Run evaluation cases")
    eval_run.add_argument("--cases", "-c", help="Path to cases JSON file")
    eval_run.add_argument("--output", "-o", help="Output report path")

    serve_p = sub.add_parser("serve-openapi", help="Start minimal HTTP server")
    serve_p.add_argument("--port", type=int, default=8765, help="Port number")
    serve_p.add_argument("--token", help="Bearer token for auth")

    sub.add_parser("tray", help="Start system tray daemon")
    sub.add_parser(
        "companion",
        help="Desktop companion (avatar + mini chat, always-on-top)",
    )

    watchdog_p = sub.add_parser("watchdog", help="Event-triggered agent watchdogs")
    watchdog_sub = watchdog_p.add_subparsers(dest="watchdog_cmd")
    watchdog_sub.add_parser("list", help="List watchdogs")
    watchdog_fire = watchdog_sub.add_parser("fire", help="Fire a watchdog event")
    watchdog_fire.add_argument("event", help="Event name")
    watchdog_fire.add_argument("--force", action="store_true")

    probe_p = sub.add_parser("probe", help="Tool-only probes (no LLM unless escalate)")
    probe_sub = probe_p.add_subparsers(dest="probe_cmd")
    probe_disk = probe_sub.add_parser("disk", help="Disk / Nix store usage probe")
    probe_disk.add_argument("--threshold", type=float, default=85.0)
    probe_disk.add_argument(
        "--escalate",
        action="store_true",
        help="Run GC advisor workflow when over threshold",
    )
    probe_disk.add_argument(
        "--force",
        action="store_true",
        help="Escalate even when under threshold",
    )
    probe_disk.add_argument(
        "--workflow",
        "--playbook",
        dest="workflow",
        default="disk-nix-gc-advisor",
        help="Workflow used on escalation",
    )

    rollback_p = sub.add_parser("rollback", help="List backups and boot generations")
    rollback_p.add_argument("--limit", type=int, default=20)

    sub.add_parser("red-team", help="Run red-team guard checks")

    secrets_p = sub.add_parser("secrets", help="Named agent secrets (not LLM provider keys)")
    secrets_sub = secrets_p.add_subparsers(dest="secrets_cmd")
    secrets_list = secrets_sub.add_parser("list", help="List secret names (no values)")
    secrets_list.add_argument("--json", action="store_true")
    secrets_set = secrets_sub.add_parser("set", help="Create or rotate a secret")
    secrets_set.add_argument("name", help="Secret name (e.g. github_token)")
    secrets_set.add_argument("--label", help="Display label")
    secrets_set.add_argument(
        "--value",
        help="Secret value (omit to prompt; prefer prompt on TTY)",
    )
    secrets_del = secrets_sub.add_parser("delete", help="Delete a secret")
    secrets_del.add_argument("name", help="Secret name")

    ws_p = sub.add_parser("workspaces", help="Local git workspace registry")
    ws_sub = ws_p.add_subparsers(dest="workspaces_cmd")
    ws_list = ws_sub.add_parser("list", help="List workspaces")
    ws_list.add_argument("--json", action="store_true")
    ws_add = ws_sub.add_parser("add", help="Add or update a workspace")
    ws_add.add_argument("--id", required=True, help="Workspace id")
    ws_add.add_argument("--path", required=True, help="Local directory path")
    ws_add.add_argument("--label", help="Display label")
    ws_add.add_argument("--github", help="owner/repo")
    ws_del = ws_sub.add_parser("delete", help="Remove a workspace")
    ws_del.add_argument("id", help="Workspace id")
    ws_dom = ws_sub.add_parser(
        "domains", help="Show/set public site domains for a workspace"
    )
    ws_dom.add_argument("--id", required=True, help="Workspace id")
    ws_dom.add_argument(
        "--set",
        help="Comma-separated domains/URLs (empty string clears)",
    )
    ws_dom.add_argument("--json", action="store_true")

    tmpl_p = sub.add_parser("templates", help="Agent workflow templates")
    tmpl_sub = tmpl_p.add_subparsers(dest="templates_cmd")
    tmpl_list = tmpl_sub.add_parser("list", help="List agent templates")
    tmpl_list.add_argument("--json", action="store_true")
    tmpl_show = tmpl_sub.add_parser("show", help="Show one template")
    tmpl_show.add_argument("id", help="Template id")
    tmpl_inst = tmpl_sub.add_parser("instantiate", help="Create instance from params JSON")
    tmpl_inst.add_argument("id", help="Template id")
    tmpl_inst.add_argument("--from", dest="from_file", required=True, help="Params JSON file")
    tmpl_inst.add_argument("--instance-id", help="Instance id")
    tmpl_inst.add_argument("--title", help="Instance title")
    tmpl_inst.add_argument("--schedule", action="store_true", help="Also save a user schedule")
    tmpl_run = tmpl_sub.add_parser("run", help="Run a saved instance")
    tmpl_run.add_argument("instance_id", help="Instance id")
    tmpl_run.add_argument("--dry-run", "-n", action="store_true")
    tmpl_instances = tmpl_sub.add_parser("instances", help="List saved instances")
    tmpl_instances.add_argument("--json", action="store_true")

    wf_p = sub.add_parser("workflows", help="Daily workflows / tasks / roadmap")
    wf_sub = wf_p.add_subparsers(dest="workflows_cmd")
    wf_sub.add_parser("show", help="Show daily.json digest")
    wf_sub.add_parser("refresh", help="Refresh GitHub Issues/PRs into daily.json")
    wf_tasks = wf_sub.add_parser("tasks", help="Local task CRUD")
    wf_tasks_sub = wf_tasks.add_subparsers(dest="workflows_tasks_cmd")
    wf_tl = wf_tasks_sub.add_parser("list", help="List tasks")
    wf_tl.add_argument("--json", action="store_true")
    wf_ta = wf_tasks_sub.add_parser("add", help="Add a task")
    wf_ta.add_argument("title")
    wf_ta.add_argument("--priority", choices=["p0", "p1", "p2"], default="p1")
    wf_ta.add_argument("--status", choices=["todo", "doing", "done"], default="todo")
    wf_tc = wf_tasks_sub.add_parser("complete", help="Mark task done")
    wf_tc.add_argument("id")
    wf_tu = wf_tasks_sub.add_parser("update", help="Update a task")
    wf_tu.add_argument("id")
    wf_tu.add_argument("--title")
    wf_tu.add_argument("--priority", choices=["p0", "p1", "p2"])
    wf_tu.add_argument("--status", choices=["todo", "doing", "done"])
    wf_rm = wf_sub.add_parser("roadmap", help="Roadmap item CRUD")
    wf_rm_sub = wf_rm.add_subparsers(dest="workflows_roadmap_cmd")
    wf_rl = wf_rm_sub.add_parser("list", help="List roadmap items")
    wf_rl.add_argument("--json", action="store_true")
    wf_ra = wf_rm_sub.add_parser("add", help="Add roadmap item")
    wf_ra.add_argument("title")
    wf_ra.add_argument("--horizon", choices=["now", "next", "later"], default="now")
    wf_ru = wf_rm_sub.add_parser("update", help="Update roadmap item")
    wf_ru.add_argument("id")
    wf_ru.add_argument("--title")
    wf_ru.add_argument("--horizon", choices=["now", "next", "later"])

    ctx_p = sub.add_parser(
        "context", help="Context window of a chat session (observe / compact)"
    )
    ctx_sub = ctx_p.add_subparsers(dest="context_cmd")
    ctx_show = ctx_sub.add_parser("show", help="Tokens used, window source, threshold")
    ctx_show.add_argument("--session", "-s", help="Session id (default: most recent)")
    ctx_show.add_argument("--json", action="store_true", help="Output as JSON")
    ctx_compact = ctx_sub.add_parser("compact", help="Summarize older turns now")
    ctx_compact.add_argument("--session", "-s", help="Session id (default: most recent)")
    ctx_compact.add_argument(
        "--keep", type=int, help="Recent messages kept verbatim (default: 8)"
    )
    ctx_compact.add_argument("--json", action="store_true", help="Output as JSON")

    focus_p = sub.add_parser("focus", help="Doomscroll / focus watchdog")
    focus_sub = focus_p.add_subparsers(dest="focus_cmd")
    focus_sub.add_parser("status", help="Show focus streak / settings")
    focus_sub.add_parser("tick", help="Run one probe tick")
    focus_snooze = focus_sub.add_parser("snooze", help="Snooze interventions")
    focus_snooze.add_argument(
        "--minutes", "-m", type=int, default=30, help="Snooze minutes (default 30)"
    )

    workflow_p = sub.add_parser(
        "workflow", help="Workspace workflow: audit gaps / plan Daily tasks"
    )
    workflow_sub = workflow_p.add_subparsers(dest="workflow_cmd")
    st_audit = workflow_sub.add_parser("audit", help="Scan workspace for structural gaps")
    st_audit.add_argument("--workspace", "-w", help="Workspace id (default: active)")
    st_audit.add_argument("--json", action="store_true")
    st_life = workflow_sub.add_parser(
        "lifecycle",
        help="Classify workspace: active / once / later / archive-candidate",
    )
    st_life.add_argument("--workspace", "-w")
    st_life.add_argument(
        "--all",
        action="store_true",
        help="Scan all registered workspaces (same as fleet)",
    )
    st_life.add_argument("--json", action="store_true")
    st_life.add_argument("--active-days", type=int, default=14)
    st_life.add_argument("--once-days", type=int, default=90)
    st_life.add_argument("--archive-days", type=int, default=180)
    st_fleet = workflow_sub.add_parser(
        "fleet",
        help="Lifecycle for all workspaces + archive candidates",
    )
    st_fleet.add_argument("--json", action="store_true")
    st_fleet.add_argument("--active-days", type=int, default=14)
    st_fleet.add_argument("--once-days", type=int, default=90)
    st_fleet.add_argument("--archive-days", type=int, default=180)
    st_plan = workflow_sub.add_parser(
        "plan", help="Create Daily tasks from missing gaps"
    )
    st_plan.add_argument("--workspace", "-w", help="Workspace id (default: active)")
    st_plan.add_argument("--json", action="store_true")
    st_plan.add_argument(
        "--no-roadmap",
        action="store_true",
        help="Do not add a roadmap chip for the gap set",
    )
    st_status = workflow_sub.add_parser("status", help="Gaps + open tasks + execute status")
    st_status.add_argument("--workspace", "-w", help="Workspace id (default: active)")
    st_status.add_argument("--json", action="store_true")
    st_next = workflow_sub.add_parser("next", help="Show next open p0/p1 task")
    st_next.add_argument("--workspace", "-w")
    st_next.add_argument("--json", action="store_true")
    st_resume = workflow_sub.add_parser(
        "resume", help="Show checkpoint + what to run next"
    )
    st_resume.add_argument("--workspace", "-w")
    st_resume.add_argument("--json", action="store_true")
    st_tstart = workflow_sub.add_parser(
        "task-start",
        help="Mark task doing + create per-task branch from default",
    )
    st_tstart.add_argument("--workspace", "-w")
    st_tstart.add_argument("--task", "-t", help="Task id (default: resume/next)")
    st_tstart.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Allow starting with a dirty worktree",
    )
    st_tfin = workflow_sub.add_parser(
        "task-finish",
        help="Validate → commit → rebase → PR → mark done (hard validate gate)",
    )
    st_tfin.add_argument("--workspace", "-w")
    st_tfin.add_argument("--task", "-t", help="Task id (default: current)")
    st_tfin.add_argument("-m", "--message", default="", help="Commit message")
    st_tfin.add_argument("--title", default="", help="PR title")
    st_tfin.add_argument("--body", default="", help="PR body")
    st_tfin.add_argument("--draft", action="store_true")
    st_tfin.add_argument(
        "--skip-rebase",
        action="store_true",
        help="Skip rebase onto default before push",
    )
    st_branch = workflow_sub.add_parser("branch", help="Create/switch ncc/workflow-* branch")
    st_branch.add_argument("--workspace", "-w")
    st_branch.add_argument("--name", help="Full branch name (must start with ncc/workflow-)")
    st_branch.add_argument("--prefix", default="work", help="Slug prefix for auto name")
    st_branch.add_argument("--task", help="Task id fragment for branch name")
    st_branch.add_argument(
        "--from-default",
        action="store_true",
        help="Checkout default branch before creating",
    )
    st_branch.add_argument("--allow-dirty", action="store_true")
    st_branch.add_argument("--json", action="store_true")
    st_val = workflow_sub.add_parser("validate", help="Run detected project validators")
    st_val.add_argument("--workspace", "-w")
    st_commit = workflow_sub.add_parser("commit", help="Stage a pathset + commit (no push)")
    st_commit.add_argument("--workspace", "-w")
    st_commit.add_argument("-m", "--message", default="ncc workflow: workspace updates")
    st_commit.add_argument(
        "--path",
        dest="paths",
        action="append",
        metavar="PATH",
        help="Stage only this path (repeatable). Default: what git reports dirty, "
        "path by path — never git add -A. Secret-shaped paths are refused either way.",
    )
    st_pr = workflow_sub.add_parser("pr", help="Push branch + open GitHub PR (gh)")
    st_pr.add_argument("--workspace", "-w")
    st_pr.add_argument("--title", default="ncc workflow updates")
    st_pr.add_argument("--body", default="")
    st_pr.add_argument("--draft", action="store_true")
    st_pr.add_argument(
        "--require-validate",
        action="store_true",
        help="Refuse PR if project validators fail",
    )
    st_merge = workflow_sub.add_parser(
        "merge", help='Merge current PR (requires --confirm CONFIRM)'
    )
    st_merge.add_argument("--workspace", "-w")
    st_merge.add_argument("--pr", help="PR number or URL (default: current branch PR)")
    st_merge.add_argument(
        "--confirm",
        required=True,
        help='Must be the literal token CONFIRM',
    )
    st_merge.add_argument(
        "--strategy",
        choices=["squash", "merge", "rebase"],
        default="squash",
    )
    st_bump = workflow_sub.add_parser(
        "bump", help='Bump package.json version (requires --confirm CONFIRM)'
    )
    st_bump.add_argument("--workspace", "-w")
    st_bump.add_argument(
        "--confirm",
        required=True,
        help='Must be the literal token CONFIRM',
    )
    st_bump.add_argument(
        "--part", choices=["major", "minor", "patch"], default="patch"
    )

    gha_p = sub.add_parser(
        "github-agent",
        help="GitHub Agent: fleet board (lifecycle / gaps / drift / tasks)",
    )
    gha_sub = gha_p.add_subparsers(dest="github_agent_cmd")
    gha_an = gha_sub.add_parser("analyze", help="Run GitHub Agent and write snapshot")
    gha_an.add_argument("--json", action="store_true")
    gha_an.add_argument(
        "--no-tasks",
        action="store_true",
        help="Do not create Daily tasks from gaps",
    )
    gha_an.add_argument(
        "--include-archived",
        action="store_true",
        help="Also plan tasks for archive-candidate workspaces",
    )
    gha_show = gha_sub.add_parser("show", help="Show last GitHub Agent snapshot")
    gha_show.add_argument("--json", action="store_true")
    gha_rights = gha_sub.add_parser("rights", help="Show or set GitHub Agent rights")
    gha_rights_sub = gha_rights.add_subparsers(dest="github_agent_rights_cmd")
    gha_rights_show = gha_rights_sub.add_parser("show", help="Show rights (default)")
    gha_rights_show.add_argument("--json", action="store_true")
    gha_rights_set = gha_rights_sub.add_parser("set", help="Update rights prefs")
    gha_rights_set.add_argument(
        "--confirm", choices=["always", "writes", "never"], help="Confirm mode"
    )
    gha_rights_set.add_argument(
        "--allow-write",
        dest="allow_write",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Allow repo writes on later runs",
    )
    gha_rights_set.add_argument(
        "--allow-processes",
        dest="allow_processes",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Allow spawning git/gh processes",
    )
    gha_rights_set.add_argument(
        "--include-archived",
        dest="include_archived",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Default: plan tasks for archive-candidates",
    )
    gha_rights_set.add_argument(
        "--autopilot",
        choices=["off", "analyze", "act-safe"],
        help="Idle/autopilot mode",
    )
    gha_rights_set.add_argument(
        "--dirty-policy",
        dest="dirty_policy",
        choices=["skip", "abort"],
        help="Dirty worktree policy",
    )
    gha_rights_set.add_argument(
        "--max-per-tick",
        dest="max_per_tick",
        type=int,
        help="Max stub applies per tick (1-20)",
    )
    gha_rights_set.add_argument(
        "--allowlist",
        help="Comma-separated workspace ids (empty=all except deny)",
    )
    gha_rights_set.add_argument(
        "--denylist",
        help="Comma-separated untouched workspace ids",
    )
    gha_rights_set.add_argument("--json", action="store_true")
    gha_rights.add_argument("--json", action="store_true")

    for name, help_txt in (
        ("arm", "Build campaign queue from latest snapshot"),
        ("tick", "Apply up to N docs stubs from campaign queue"),
        ("status", "Show campaign / autopilot status"),
        ("pause", "Pause running campaign (resume later)"),
        ("resume", "Resume paused campaign"),
        ("act", "Arm + one tick (optional --analyze)"),
    ):
        p = gha_sub.add_parser(name, help=help_txt)
        p.add_argument("--json", action="store_true")
        if name == "tick":
            p.add_argument("--max", type=int, help="Override maxPerTick")
            p.add_argument(
                "--interactive",
                action="store_true",
                help="Treat as attended (confirm=always still blocks writes)",
            )
        if name == "act":
            p.add_argument(
                "--analyze",
                action="store_true",
                help="Run analyze before arming",
            )
            p.add_argument(
                "--interactive",
                action="store_true",
                help="Attended act (same policy, for UI parity)",
            )

    sc_p = sub.add_parser(
        "site-check",
        help="Website-check wave (TLS, security headers, SEO, externals)",
    )
    sc_sub = sc_p.add_subparsers(dest="site_check_cmd")
    sc_run = sc_sub.add_parser("run", help="Check all workspace domains")
    sc_run.add_argument("--workspace", help="Limit to one workspace id")
    sc_run.add_argument("--json", action="store_true")
    sc_show = sc_sub.add_parser("show", help="Show latest site-check snapshot")
    sc_show.add_argument("--json", action="store_true")
    sc_one = sc_sub.add_parser("check", help="Check one URL/domain now")
    sc_one.add_argument("url", help="Domain or URL (e.g. scan.fr4iser.com)")
    sc_one.add_argument("--json", action="store_true")

    mcp_p = sub.add_parser("mcp-install", help="Install an MCP marketplace template")
    mcp_p.add_argument("name", help="MCP template name (git, github, …)")
    mcp_p.add_argument("--workspace", help="Workspace id for {{workspace.path}}")
    mcp_p.add_argument(
        "--secret",
        action="append",
        default=[],
        help="ENV=secret_name (e.g. GITHUB_PERSONAL_ACCESS_TOKEN=github_token)",
    )
    mcp_p.add_argument("--as", dest="install_as", help="Install under a custom server name")

    args = parser.parse_args(argv)
    command = args.command or "gui"

    if command == "tools":
        return _cmd_tools(args)

    if command == "mcp":
        from core.runtime.mcp_server import run_mcp

        settings = with_cached_credentials(Settings.from_env(client_mode="mcp"))
        run_mcp(settings)
        return 0

    if command == "tool":
        return _cmd_tool(args)

    if command in ("chat", "cli"):
        settings = Settings.from_env(client_mode="chat")
        # Flag wins over settings; None/0 → settings.chat_max_rounds (unlimited).
        return run_chat(settings, max_rounds=getattr(args, "max_rounds", None) or None)

    if command == "agent":
        if args.agent_cmd == "run":
            return _cmd_agent_run(args)
        parser.print_help()
        return 1

    if command == "jobs":
        if args.jobs_cmd == "list":
            return _cmd_jobs_list(args)
        if args.jobs_cmd == "show":
            return _cmd_jobs_show(args)
        if args.jobs_cmd == "log":
            return _cmd_jobs_log(args)
        parser.print_help()
        return 1

    if command == "maintenance":
        if args.maintenance_cmd == "run":
            return _cmd_maintenance_run(args)
        parser.print_help()
        return 1

    if command == "permissions":
        if args.permissions_cmd == "show":
            return _cmd_permissions_show(args)
        parser.print_help()
        return 1

    if command == "chain":
        if args.chain_cmd == "release":
            return _cmd_chain_release(args)
        parser.print_help()
        return 1

    if command == "presence":
        if args.presence_cmd == "status":
            return _cmd_presence_status(args)
        if args.presence_cmd == "pause":
            return _cmd_presence_pause(args)
        if args.presence_cmd == "resume":
            return _cmd_presence_resume(args)
        parser.print_help()
        return 1

    if command == "approve":
        return _cmd_approve(args)

    if command == "knowledge":
        if args.knowledge_cmd == "sync":
            return _cmd_knowledge_sync(args)
        parser.print_help()
        return 1

    if command == "export":
        if args.export_cmd == "session":
            return _cmd_export_session(args)
        if args.export_cmd == "job":
            return _cmd_export_job(args)
        if args.export_cmd == "latest":
            return _cmd_export_latest(args)
        parser.print_help()
        return 1

    if command == "eval":
        if args.eval_cmd == "run":
            return _cmd_eval_run(args)
        parser.print_help()
        return 1

    if command == "serve-openapi":
        return _cmd_serve_openapi(args)

    if command == "tray":
        return _cmd_tray(args)

    if command == "companion":
        from companion.window import run_companion

        return run_companion()

    if command == "harness":
        from harness import available_harnesses, get_harness

        if args.harness_cmd == "probe":
            info = get_harness(args.name).probe()
            print_info(f"{info.name}: {'ok' if info.available else 'missing'} — {info.detail}")
            return 0 if info.available else 1
        # status (default)
        for info in available_harnesses():
            mark = "OK" if info.available else "--"
            print_info(f"[{mark}] {info.name:8}  {info.detail}")
        return 0

    if command == "voice":
        rest = [a for a in (args.voice_args or []) if a != "--"]
        if rest and rest[0] == "daemon":
            # Service entrypoint (ncc-voice-daemon wrapper → systemd user unit).
            # The layout gate requires every wrapper to bind the one entrypoint
            # (`python -m cli`), so the daemon is reachable as `voice daemon`.
            from voice.daemon import main as daemon_main

            return daemon_main()
        from voice.cli import main as voice_main

        return voice_main(rest)

    if command == "watchdog":
        return _cmd_watchdog(args)

    if command == "probe":
        if args.probe_cmd == "disk":
            return _cmd_probe_disk(args)
        print_err("Usage: ncc ai probe disk [--threshold 85] [--escalate]")
        return 1

    if command == "rollback":
        return _cmd_rollback(args)

    if command == "red-team":
        return _cmd_red_team(args)

    if command == "secrets":
        return _cmd_secrets(args)

    if command == "workspaces":
        return _cmd_workspaces(args)

    if command == "templates":
        return _cmd_templates(args)

    if command == "workflows":
        return _cmd_workflows(args)

    if command == "context":
        return _cmd_context(args)

    if command == "focus":
        return _cmd_focus(args)

    if command == "workflow":
        return _cmd_workflow(args)

    if command == "github-agent":
        return _cmd_github_agent(args)

    if command == "site-check":
        return _cmd_site_check(args)

    if command == "mcp-install":
        return _cmd_mcp_install(args)

    from window.app import run_gui
    return run_gui(Settings.from_env(client_mode="chat"))


if __name__ == "__main__":
    raise SystemExit(main())
