# NCC AI Assistant

Chat with an LLM about your NixOS Control Center config, or expose the same
tools to Cursor / Claude Code via MCP.

**Definitions (Workflow / Skill / Cron / Tool / Plugin):** [surfaces.md](./surfaces.md)  
Feature map: [roadmap.md](./roadmap.md).

## Enable (NCC host)

```nix
{
  enable = true;
  endpoint = "https://llm.example.com/v1";
  allowWrite = true;
  mcpAllowWrite = false;
  allowRebuild = false;

  agent = {
    profile = "read-only";
    confirm = "writes";

    # Opt-in schedules (uncomment / copy). Safe: workflow + dryRun + read-only.
    # schedules.daily-health = {
    #   enable = true;
    #   onCalendar = "*-*-* 03:15:00";
    #   workflow = "health-report";
    #   profile = "read-only";
    #   dryRun = true;
    #   maxSteps = 15;
    # };
    # schedules.weekly-module-audit = {
    #   enable = true;
    #   onCalendar = "Sun *-*-* 04:00:00";
    #   workflow = "unused-modules-dry-run";
    #   profile = "read-only";
    #   dryRun = true;
    #   maxSteps = 30;
    # };
  };
}
```

## Import from another flake

Pull this module (plus runtime) without copying a full NCC host tree:

```nix
inputs.ncc.url = "github:fr4iser90/NixOSControlCenter?dir=nixos";

# nixosSystem:
specialArgs = inputs.ncc.lib.mkNccSpecialArgs {
  inherit (pkgs) lib;
  systemConfig.modules.specialized.ncc-assistant.enable = true;
};
modules = [
  inputs.ncc.nixosModules.ncc-runtime
  inputs.ncc.nixosModules.ncc-assistant
];
```

Guide: [flake-exports.md](../../../../../docs/developing/flake-exports.md).

**Auth:** on 401/403 the GUI/CLI prompts once and caches
`~/.config/ncc-assistant/credentials.json` (0600). Optional `apiKeyFile` for
sops/agenix.

Rebuild after enabling so `ncc ai` / `ncc-assistant` packages are installed.

## Recommended schedules

| Name | When | Kind | Notes |
|------|------|------|--------|
| `daily-disk-probe` | 02:45 | **probe** | Tool-only; LLM only if root ≥ 85% |
| `daily-health` | 03:15 | agent | LLM health narrative |
| `weekly-module-audit` | Sun 04:00 | agent | unused modules (dry-run) |

Defaults are **off**. Load via **Schedules** tab or copy from `template-config.nix`.

```bash
# Probe only (no LLM)
ncc-assistant probe disk --threshold 85
ncc-assistant tool disk_nix_report --args '{"threshold_pct":85}'

# Escalate to advisor if over threshold
ncc-assistant probe disk --threshold 85 --escalate

# Force advisor even when OK
ncc-assistant probe disk --force --escalate
ncc-assistant agent run --workflow disk-nix-gc-advisor
```

## Permission ladder (ceiling, grants, floor, budgets)

Autonomy is a ladder, not a switch: the **host is the ceiling**, a schedule or a single run
narrows it. Nothing below may widen it — asking for more than the ceiling **refuses the run**
instead of quietly doing less.

```nix
# systemConfig … ncc-assistant
grants.repoCeiling = "pr";   # observe → propose → commit → push → pr → merge → release
grants.budget = { maxPrsPerDay = 3; maxOpenAgentPrs = 5; };

agent.schedules.nightly-ship = {
  enable = true;
  onCalendar = "*-*-* 02:30:00";
  workflow = "autonomous-agent-ship";
  permissions = {
    repo = "pr";        # may only lower grants.repoCeiling
    system = "none";    # none | config-write | rebuild — ceiling is allowWrite / allowRebuild
    budget = { maxRunsPerDay = 1; };
  };
};
```

Left `null`, `permissions.repo` / `.system` derive from `dryRun` / `profile` / `allowWrite`, so a
host that sets nothing keeps behaving as before. `merge` and `release` still need the `CONFIRM`
token on top of their step.

```bash
ncc ai permissions show                              # ceiling, this run, ladder, floor, budget
ncc ai permissions show --grant repo=merge --json    # preview a run; exits 1 when it breaks the ceiling
ncc ai agent run --grant repo=pr --grant system=none --workflow autonomous-agent-ship
```

A **repository** may run below that ceiling without waiting for a host rebuild — one committed file:

```json
{ "version": 1, "repo": "commit" }
```

`.ncc/permissions.json` narrows the repo axis for every run in that checkout, and nothing else:
there is no `system` key — the machine is the host's to bound, and a file that claims it is
refused rather than ignored. It is read out of `HEAD`, never the working tree, because the working
tree is exactly what a bounded run is allowed to write; deleting, widening or corrupting the file
on disk moves the ceiling by nothing at all. It only ever lowers: a file naming a step *above* the
one the run holds is recorded `ceiling_ignored=<step>` and the grant stays the narrower answer.
A file the ladder cannot parse floors the axis instead of reading as absent — the audit line says
`ceiling=repo_ceiling_invalid` and `permissions show` prints the same token, so "my repo lowered
nothing" and "my repo's file is broken" stay two different answers.

The owner commits it by hand. A run may not touch it: see `denied_repo_ceiling_path` below.

**Floor** — refused by code with no option that re-enables it. Each hit writes one `floor_denied`
line to `audit.jsonl`:

| Code | Refused because |
|------|-----------------|
| `denied_force_push` | `--force` / `-f`, a `+refspec`, or a `force` push-option |
| `denied_hook_bypass` | `--no-verify`, `--no-gpg-sign`, `-c commit.gpgsign=…` |
| `denied_protected_branch` | pushing to, or merging onto, `main` / `master` |
| `denied_blanket_path` | `git add -A` / `.` / `*` — a commit takes a named pathset |
| `denied_secret_path` | pathset touches `.env*`, `*.pem`, `*credential*`, `secrets.json` |
| `denied_repo_ceiling_path` | the run stages **or untracks** anything under `.ncc/` — the file that lowers its own ladder is the owner's, in either direction of the index |
| `denied_path_outside_repo` | pathset leaves the checkout (`../…`, absolute) |
| `denied_non_agent_branch` | commit / push / PR while not on a `ncc/…` branch |
| `denied_shell_git_write` | `git commit` / `push` / … inside a shell string — it carries no grant, no branch floor, no audit line, so the write capability is gone; reads survive |
| `merge_base_unknown` | `gh` returned no `baseRefName`, so the merge target is unknown — not merged |

A merge asks the **PR** where it lands (`gh pr view --json baseRefName`), never HEAD: HEAD says
where the commits are, the PR says where they end up. Outside a granted run the `CONFIRM` token
stays the human decision that keeps trunk reachable — the ladder binds agents, not the person
holding the token.

Budgets are counted **before** the LLM call, so a breach costs nothing. Day is UTC, `0` switches a
counter off, `null` keeps the default:

| Counter | Default | When exceeded |
|---------|---------|---------------|
| `maxRunsPerDay` | no limit | schedule skipped with `budget_runs`, the unit still exits 0 |
| `maxPrsPerDay` | 3 | work stops at `push` — branch on the remote, PR held for tomorrow |
| `maxDiffLines` | 800 | commit refused and unstaged, work stays local, task stays open |
| `maxOpenAgentPrs` | 5 | no new PR until one lands or is closed |

Every decision carries its actor (`schedule:nightly-ship`, `cli`, `companion`), so
`ncc-assistant approve list` reads back as "nightly-ship asked to merge, allowed 41 s later".
Schedules can also wait on each other — see `after = "…"` below.

## Confirm: who answers the prompt

`agent.confirm` (host default `writes`) decides **which** calls get asked about:
`always` = every tool, `writes` = write/rebuild levels, `never` = nobody. On a interactive run
(`ncc ai`, the GUI, MCP) that question goes to a person — notification, approve dialog, 300 s
before it counts as denied.

On a **schedule there is no person, and the grant answers instead.** The approval for a timer is the
`permissions.*` you wrote in Nix at deploy time: a granted `system = "config-write"` lets the unit's
write through immediately, and a refused one names the rule that refused it
(`grant_insufficient`, `confirm_without_grant`) instead of reporting a click nobody made. One
`confirm_answered` line per answered prompt, with the grant's actor. So a schedule that needs a
prompt to proceed was never runnable unattended — that is a config error, and it reads like one:
`confirm = "always"` on a schedule refuses non-ladder tools with `confirm_needs_human`
rather than waiting out the timeout.

```nix
agent.confirm = "writes";                 # the host's declaration
agent.schedules.nightly-ship.confirm = "always";  # may ask MORE than the host
agent.schedules.nightly-audit.confirm = "never";  # refused: clamped to "writes" + eval warning
```

**`confirm` may only ever ask more, never less** — narrowing moves toward `always`, which is the
opposite direction to a permission-ladder step, so it has its own clamp. The rule holds at
evaluation (the unit is handed the narrowed value and the disagreement warns), in the wrapper (an
`AGENT_CONFIRM` set in the environment may not widen it either), and on the command line:

```bash
ncc ai agent run --goal "…" --confirm always   # ok — asks more than the host
ncc ai agent run --goal "…" --confirm never    # exit 2: may ask more, never less
ncc ai permissions show                        # prints the effective confirm mode
```

An unknown value, an empty one, or a wider ask than the host falls back to the host's mode — the
narrow stage is always the unit's or the host's, never the caller's. Without a grant on the process
at all (`ncc ai` typed by hand), nothing changed: the person at the prompt is still the approver.

## Which account a schedule runs as

`agent.runAsUser` names the account every scheduled run executes as. It is a **host-wide** choice:
one account for all schedules, never one per schedule — what differs per schedule is only whether it
keeps root (below).

**Default (`null`) — root, borrowing a home.** The unit stays root and the run preamble *guesses* a
home: it walks the normal users in `users.users` and takes the first one owning a
`~/.config/ncc-assistant`. That is a root process reading that person's files — secrets, sessions,
workspaces — while the audit line says only `schedule:<id>`. It is also why agent git verbs died as
`dubious ownership` refusals: git compares the process uid against the repository owner, and a root
process never matches a repository owned by you. `safe.directory` does not fix this; it only hushes
git's complaint for a process that still holds root.

```nix
agent.runAsUser = "alice";   # must be a key in users.users, else evaluation refuses
```

Three things change at once: the unit gets `User=alice`; `HOME` and `XDG_CONFIG_HOME` come from
`users.users.alice.home` instead of being guessed, so a timer can no longer read a home it was not
granted; and actor and file owner become the same uid, which is what lets an operator read
`~/.config/ncc-assistant/audit.jsonl` and know whose files each line actually touched. Check what a
live unit carries:

```bash
systemctl show -p User ncc-assistant-schedule-<id>.service
ncc ai permissions show                        # the grant this run resolved, not the declared one
```

**The one exception, named at evaluation.** A schedule whose *resolved* grant reaches
`system = "config-write"` or `"rebuild"` keeps root even when `runAsUser` is declared — `/etc/nixos`
and `nixos-rebuild` both need it, and a run denied at the write its own grant authorised would read
as a broken agent rather than as a wrong expectation. Nix prints which schedules those are
(`keeps running as root although agent.runAsUser = …`) so nobody reads the host as "all runs
unprivileged"; lower `permissions.system`, `allowWrite` or `allowRebuild` on that schedule to drop it
to the declared account too.

**Chained schedules.** The wake step (`ExecStartPost=`) is prefixed `+`, so that one line keeps root
— a plain account may not ask systemd to start a sibling unit. The *decision* to wake is still asked
of the run's own account through `runuser`, because `ncc-assistant` appends it to `audit.jsonl` and a
root-owned audit file inside the operator's home would lock the GUI out of the history this run made.
`ExecStart=` keeps its restrictions, so the agent itself still never gets `systemctl`.

A declared account that is not a key in `users.users` fails evaluation by name rather than producing
a unit whose `User=` systemd would refuse at start.

## Poll schedules (change-driven, not clock-driven)

A poll fires on a monotonic interval and **skips the run when nothing changed** — it is the only
schedule kind that can be cheap enough to run every fifteen minutes:

```nix
agent.schedules.workspace-drift = {
  enable = true;
  trigger = "poll";
  pollInterval = "15min";
  pollWatch = [ "workspace:ncc" "file:/var/lib/ncc/facts.json" ];
  permissions = { repo = "propose"; system = "none"; };
};
```

The timer gets `OnBootSec=`/`OnUnitActiveSec=` only: no `OnCalendar`, no `Persistent` — a poll has
no missed slot to catch up, and a boot would otherwise stack every interval since shutdown into
one model call. `pollWatch` is what the change hash is computed over: `workspace:<id>` hashes HEAD,
branch and `git status --porcelain` (an uncommitted edit counts), `file:/abs/path` hashes the bytes;
a file that does not exist is a state too, so the tick it appears in is not skipped.

The hash is compared **before** the budget counters, the lock and the first LLM call, and it is
written only when a run *finishes*: an unchanged tick costs nothing and is not charged to
`maxRunsPerDay`, and a run that crashed or was cancelled retries the same state instead of
burning it. The unit exits 0 with `poll_unchanged` — systemd must not see 5 000 failed units a day.

Asking for something the guard cannot read is a **refusal**, never an "unchanged": an unregistered
workspace id or an unreadable file yields `poll_state_unknown`. That is deliberate — a gate that
guesses "unchanged" once makes the schedule quietly never run again. Evaluation refuses the shapes
that could only burn a model (a poll without `pollInterval` or `pollWatch`, an unusable watch entry,
`trigger = "poll"` on a probe, `pollWatch` on a calendar schedule, a calendar without `onCalendar`).
Read it back with `ncc ai permissions show` — the poll gate and its watch list are in the payload.

## Chained schedules (after another schedule completed)

`after` makes one schedule's completion the trigger for another, so `audit → ship` is declared
instead of two timers guessed apart:

```nix
agent.schedules.nightly-audit = {
  enable = true;
  onCalendar = "*-*-* 03:00:00";
  permissions = { repo = "propose"; system = "none"; };
  goal = "Audit the config and write the report.";
};
agent.schedules.ship-after-audit = {
  enable = true;
  after = "nightly-audit";          # no onCalendar: nothing but the completion wakes it
  permissions = { repo = "pr"; system = "none"; };
  goal = "Ship what the audit found.";
};
```

A chained schedule gets **no timer** unless it also sets `onCalendar` (then the clock runs as
well, and one completion still starts it only once). systemd cannot express this itself:
`OnUnitInactiveSec=` is measured relative to *the unit the timer itself activates*, so a timer can
never wait on a sibling schedule. The upstream unit's `ExecStartPost` asks
`ncc-assistant chain release --schedule <id>` and starts the dependents only if that answers yes —
inside a store script built at evaluation time, so the agent's own shell tools never hold
`systemctl` and finishing a chain grants a run no new capability.

Nothing woke means nothing was claimed. A run the chain, poll or budget gate held still exits 0,
and a `completed` left on disk by an *earlier* start of the same unit proves nothing about this
one, so the release checks the outcome recorded by this `$INVOCATION_ID` and refuses otherwise.
The downstream checks for itself before the budget counters and the first LLM call and skips with
one of `chain_upstream_unknown` / `chain_upstream_not_completed` / `chain_upstream_acted` —
`unknown` is never read as `completed`, so "nothing ran" and "it finished" stay different answers.

A completion is spent by a **finished** run only: a downstream that crashed or was cancelled keeps
its wake-up, one completion starts it exactly once, and the next completion wakes it again. Only a
schedule's own unit may record an outcome — a human `ncc ai agent run` and the idle sweep write
nothing, so neither can fake a completion for something waiting on it.

Evaluation refuses a chain that could only sit silent: `after` pointing at itself, at an id no
schedule on this host declares (the message lists the ids that do), at a schedule that is switched
off, at a `kind = "probe"` schedule, or around a loop. Read it back with
`ncc ai permissions show` — the run's `after`, how that upstream last ended and when this schedule
acted on it are all in the payload; `ncc ai chain release --schedule <id>` exits 0 only when
waking is allowed.

## GUI

```bash
ncc ai          # Qt window (default)
ncc ai gui
ncc ai chat     # terminal fallback
ncc ai companion   # desktop avatar + multi-chat (always-on-top)
# or: ncc-assistant-companion
# Companion owns a tray icon: × / minimize → hide to tray (campaigns keep running);
# Quit only from the tray menu. Separate ``ncc ai tray`` is the presence daemon when
# Companion is not open — avoid running both (two icons).
# Sessions ▾ (F2 rename, Move to workspace) → companion-chats.json (empty 0-msg chats skipped)
# Resize · workspace/harness chips · MCP marketplace · templates with param dialog
# More → Theme (Dark/Midnight/Light) · avatar skin · inject NCC MCP into qwen/dsh
# Thinking/tools collapsed; multi-turn history folded into harness prompts.

ncc ai harness status              # native / qwen / dsh availability
ncc ai agent run --harness qwen --goal "…"
ncc ai agent run --verbose --goal "…"   # full thinking/tool dumps
# agent.harness / agent.codingHarness in systemConfig (auto routes git/coding templates)
```

Tabs: **Chat**, **Agent**, **Workflows**, **Tools**, **Jobs**,
**Cron**, **Plugins**, **Settings**.

**History sources:** the History sidebar keeps own assistant chats and foreign
ones apart (**NCC** / **Qwen Code**). The **Qwen Code** tab reads the live
sessions (`~/.qwen/projects/*/chats/*.jsonl`) through a transcript adapter —
every click loads the current transcript, so it cannot go stale the way a
snapshot does (measured 2027-01-02: an imported copy held 1 297 messages with
no thinking at all while the same Qwen file carried 1 499 thought parts).
A live session is read-only for NCC: sending a turn runs
`qwen --resume <id>` in the session's own directory (Qwen namespaces sessions
per project — resuming from another directory answers „No saved session
found"), and Qwen writes its own file; NCC then re-reads it. „+" still imports
a session into the assistant's store as a copy you can continue natively —
those copies keep their `source` marker across every rewrite.

Transcript reading and transcript writing are separate adapters:
`harness/transcript/` (read + interpret: `list_sessions`, `load`, `cwd_of`) versus
`harness/` (send a turn). Both resolve by name and are linked through the
`source` key (`native` / `qwen` / `claude`). `harness/transcript/claude.py` is a
skeleton: it lists Claude Code sessions but refuses to interpret them until
sidechains, `toolUseResult` and command wrappers have a rule.

**Follow-up suggestions:** after every error-free turn the model predicts what
you would type next and shows 1–3 clickable chips above the composer (owner,
2027-01-02 — after Qwen Code's own follow-up suggestions). A click **fills the
composer**; sending stays your decision. The prediction is one small extra
LLM call on the session's model, never a tool call, and it works the same for
native chats and live Qwen sessions. Quality filters follow Qwen's: 2–12 words,
no markdown, no praise, no slash/shell commands (a click can never auto-execute
one). Settings → **4b · Trace display**: *Follow-up suggestions* on/off
(default on) and how many chips (1–3, default 2); the change applies live.

**Harness in the chat toolbar is real** (owner, 2027-01-02): with **Harness =
qwen**, a chat turn runs through the Qwen Code harness — qwen brings its own
tools (shell, read/edit, …) and the turn's tool rounds render like the ones in
the Qwen tab. The first answer carries qwen's session id; the next turn resumes
the same qwen session (`--resume`, in the session's own directory), so a chat
keeps its tool memory. The chat's history keeps the user/assistant text either
way. With **Harness = native** (and `auto`), the chat stays the NixOS
control-plane assistant: its built-in tools are the module/config/memory set —
no general shell — and writes ask through the confirm dialog.

**Approval selector** next to the harness combo (owner wanted the VSCode-style
permission symbol): *Ask Approval / Auto Edit / Classifier / Full Access
(yolo)* maps to qwen's `--approval-mode`. It applies to qwen turns only and is
disabled (grey) for native. Headless qwen cannot ask, so a mode that would ask
means qwen declines those calls — pick *Full Access (yolo)* for the VSCode-like
"does everything" behaviour. Persisted per window
(`preferences.json`: `chat_approval_mode`, default yolo).

**Working directory per chat** (owner, 2027-01-02 — chats belong to different
projects): the folder chip next to the approval combo shows the directory the
qwen turns of *this* chat run in; a click opens the recent-folder list or a
folder dialog. The choice is stored on the chat (`qwen_cwd` in the session
file) and survives reopening it; a live Qwen transcript shows its own folder.
New chats inherit the global default (Settings → **4b**, *Qwen folder*), then
the most recently used folder, then the folder of the most recent live Qwen
session (the project you are working in with Qwen Code right now), then home —
but never the previous chat's project: **New** clears the qwen chain and its
folder. The chip is grey for
native, like the approval combo.

**Retry / timeouts:** Chat and Companion show **Retry** after an error (resends the
last user message). Settings → **4c · LLM request**: HTTP timeout (default 300s)
and auto-retries on transient failures before the first streamed token
(`preferences.json`: `llm_timeout_sec`, `llm_retries`).

**Capacity & idle (Settings 4d):** `max_concurrency` (1–8), `idle_mode`
(`off` / `schedules` / `schedules+backlog`), `idle_after_min`, `idle_max_jobs`.
Agent / template / harness starts go through the capacity governor (“at capacity”
when full). Idle sweep (Companion timer) may start due schedules / `idle-ok`
templates when armed; presence `paused` disables idle.

**Surfaces (Companion / GUI):** **Workflows** (once or Cron) ·
**GitHub Agent** (fleet board) · **Plugins** (desktop extras, e.g. Doomscroll) ·
**Tools** · **MCP** · **Workspaces** · **Cron**. There is **no Daily board**.
See [surfaces.md](./surfaces.md).

**Playbooks removed:** former playbook ids are Workflow catalog entries under
`data/agents/*.json` (Companion ▶ Workflows). Start `project-drift-audit`,
`workspace-audit`, `workspace-brief`, `github-code-review`, etc. from Workflows
(configure / run once) or Cron.

**Briefing:** workflow `workspace-brief` — run Once or schedule under
**Cron**. Not a plugin.

### GitHub Agent

Companion rail **GitHub** → **Start agent**: readiness (token/MCP/bins) then a
deterministic fleet run (`run_github_agent`) that audits every registered
workspace, classifies lifecycle, optionally extracts Daily `gap:<id>` tasks,
writes `~/.config/ncc-assistant/github-agent/snapshot.json`, and records a job +
audit. The GitHub rail is zoned: action buttons, campaign strip, workspace board
(only). Click a board row to set ★ active workspace. **Rights** / **Campaign** /
**Facts** sit on the strip. DE/AT/CH elevate missing impressum/privacy to **p0**
for every registered workspace — the analyzer does **not** know public vs private
or “is a website”; NixOS modules and harnesses look the same as web apps. Treat
legal stubs as optional docs scaffolding unless the repo actually ships a public
surface; use wave filter, allowlist, or **Skip forever** for the rest.
Archive-candidates stay on the board; task planning skips them unless rights/CLI
include archived.

CLI: `ncc ai github-agent analyze|show|rights|arm|tick|status|pause|resume|act`  
Catalog workflow id: `github-agent` (narrates the snapshot; not a second
orchestrator). Plan SSOT: [plans/40-github-agent.md](./plans/40-github-agent.md).
Autonomy (multi-day campaign + docs stubs + autopilot):
[plans/41-github-agent-autonomy.md](./plans/41-github-agent-autonomy.md).

**Act / Autopilot:** After analyze, **Act wave** arms `github-agent/campaign.json`
and applies up to `maxPerTick` deterministic docs stubs under Rights page
(allowWrite, workspace allow/deny pickers, dirty=skip, wave filter, clean-only).
**Campaign dashboard** = queue/done/skipped + skip-forever. Header chip shows
autopilot/status/queue. First Act after enabling writes confirms. Companion and
`ncc ai tray` share one tray owner. Never auto-commits or pushes.

**Site-check wave:** Attach public domains to a workspace (**Domains…** or
`ncc ai workspaces domains --id WS --set scan.fr4iser.com,fr4iser.com`), then
**Site-check wave** / `ncc ai site-check run`. Local static check (no myline API):
TLS expiry, HTTP→HTTPS, 6 security headers, basic SEO, first-paint external
`src`/`href`. Private/localhost targets refused. Results:
`~/.config/ncc-assistant/site-checks/latest.json`.

**Repo automation:** register a git root under Workspaces (★ active), then run
workflows (`autonomous-agent-run`, creators, `workspace-brief`, …)
Once or via Cron. Helpers: `ncc ai workflow audit|plan|task-start|task-finish|…`
(`task-finish` refuses PR if validators fail; `merge`/`bump` need `--confirm CONFIRM`).

**Doomscroll prevention:** Feature **plugin** under the **Plugins** tab (not
Settings, not MCP). Watch (Apps + Sites enums) → When → On interrupt → Session.
Sites drive match + nft domains. Defaults: off · Firefox · YouTube Shorts · 20 min ·
clips off · cooldown 30 · net block off · companion · pause+jump on.
Always-on NixOS hosts (like Windows hosts file):

```nix
# systemConfig … ncc-assistant
focus.hostsBlock.enable = true;
focus.hostsBlock.domains = [ "youtube.com" "www.youtube.com" "tiktok.com" ];
```

→ `networking.extraHosts` (0.0.0.0 / ::1). **Domains only** — not `/shorts/` path.
Timed lockout uses `ncc-focus-netblock` (nft + browser peer harvest + conntrack
flush) then navigates the feed tab to `about:blank` (wtype/xdotool) so cached
SPA clips cannot keep playing. Shorts include CDN hosts (`googlevideo.com`, …).
Check `ncc ai focus status` → `net_block.active` (uses lockout marker; raw nft
list often needs root). Needs `wtype` on Plasma Wayland for leave-tab.
CLI: `ncc ai focus status|tick|snooze`.

**Companion:** frameless overlay — drag avatar to move, resize via corner grip,
session picker (grouped by workspace), Workflows / GitHub Agent / Cron / Plugins / Tools / MCP / Workspaces.
Plugins panel: toggle enable, Configure dialog, Grant net-block (Doomscroll opt-in;
Polkit allows `ncc-focus-netblock` without password for active sessions).
Default chrome theme is **Dark** (More → Theme; also Midnight / Light).
Avatar animates idle / thinking / speaking / paused / error; idle badge when
sweep is armed.

## Agent

```bash
ncc-assistant agent run --goal "Check system health" --dry-run
ncc-assistant agent run --workflow health-report
```

Profiles: `read-only` (default), `config-writer`, `ops`
Aliases: `cautious` → config-writer, `autonomous` → ops

## Voice (wake word → agent → TTS)

Voice is a feature of this module — the agent runtime is the brain, there is
no separate intent engine (the standalone `voice-control` module was folded
in 2026-12-23; its rule engine/allowlist is deleted).

**Activate via CLI (recommended)** — these write the `voice` submodule into the
host monolith (timestamped backup first), run `ncc system update --local`, and
start/stop the `ncc-voice` user service, so `systemConfig.nix` is never edited
by hand:

```bash
ncc ai voice enable --engine openwakeword --wake-word-model hey_jarvis \
  --harness qwen --tts-model de_DE-kerstin-low \
  --endpoint https://audio.example.com \
  --api-key-file ~/.config/ncc/voice-api-key --api-header-name X-API-KEY
ncc ai voice set-gateway https://audio.example.com  # change only the audio gateway
ncc ai voice set-gateway --reset                    # inherit the assistant endpoint
ncc ai voice set-wake-word alexa                    # change only the spoken keyword (wakeWord.model)
ncc ai voice set-tts de_DE-thorsten-high            # change only the voice (tts.model + tts.voice)
ncc ai voice set-model voice                        # change only the qwen model/provider (agent.model)
ncc ai voice set-busy feedback                      # change only the busy behaviour (busyPolicy)
ncc ai voice set-reply notification                 # reply channel: window instead of speech (tts.enable)
ncc ai voice disable
```

The equivalent declarative form (what `enable` produces):

```nix
systemConfig.modules.specialized.ncc-assistant = {
  enable = true;
  voice = {
    enable = true;
    wakeWord.engine = "openwakeword"; # or "ptt" (socket-only trigger)
    wakeWord.model = "hey_jarvis";    # cached under ~/.cache/ncc-voice/models/
    agent.harness = "qwen";           # null = assistant default resolution
    agent.approvalMode = "yolo";      # headless-qwen tool approval (see below)
    agent.responseLanguage = "de";    # voice reply language + TTS brevity (see below)
    agent.model = "voice";            # qwen provider for voice turns, e.g. no-thinking (see below)
    busyPolicy = "queue";             # wake word during a running turn (see below)
    tts.enable = true;                # false = reply as notification window (see below)
    # Piper-backed gateways know the voice name as the model id:
    tts.model = "de_DE-kerstin-low";  # model="tts" would answer 404 there
    # Audio-gateway overrides (null = the assistant's endpoint/key):
    # endpoint = "https://audio.example.com";
    # apiKeyFile = "/home/you/.config/ncc/voice-api-key";
    # apiHeaderName = "X-API-KEY";
  };
};
```

Gateway STT/TTS default to the assistant's own endpoint/key (env chain
`NCC_VOICE_*` → `NCC_ASSISTANT_*` → `OPENAI_API_KEY`, key file included) —
one gateway config for chat, agent and voice. Where the audio gateway
differs from the chat one (different address, header or key file), set
`voice.endpoint`, `voice.apiKeyFile` and `voice.apiHeaderName`.

After STT the transcript appears in a small **editable confirmation popup**
before it goes to the agent — so a mishearing can be corrected instead of
reaching the agent verbatim. The popup shows a countdown (default 5 s —
raised from 3 s on 2026-12-23: the old countdown auto-sent around a
cancel-click, leaving no margin to read and correct) and then sends
automatically. The transcript field is a **multi-line, auto-growing edit**:
long commands stay readable via word-wrap instead of scrolling sideways
(min 2 lines, scrollable past ~8; owner, 2027-01-01). **Enter** sends at once
(an event filter re-routes it — the multi-line field would otherwise eat it as
a line break), **Esc**/Cancel discards the turn (no agent, no TTS — the
journal logs an explicit `Abbruch: vom Nutzer verworfen` line). The **first
edit pauses the countdown** — correcting a transcript no longer races the
timer; Enter/Esc finish the turn (owner, 2027-01-01). The **Mikrofon** button has two modes
(same owner date): a short **click** records until silence (as before);
**holding** the button records while held and the release ends the recording
(push-to-talk, 0.4 s threshold). The dictation is *inserted at the cursor* —
the existing transcript never disappears (at the text end a space keeps
words apart). Record → STT runs in a worker thread (the popup stays
responsive); closing the popup stops the recording and discards its audio.
Edited text reaches the harness verbatim. If the daemon cannot reach a display, the
transcript is sent directly — the voice flow never blocks on a missing GUI.
Configure with:

```nix
voice.confirm = {
  enable = true;          # false = direct send (pre-confirmation behaviour)
  timeoutSeconds = 5;     # countdown length (seconds)
  onTimeout = "send";     # send | cancel — action when the countdown expires
};
```

The reply channel is switchable: `voice.tts.enable = false` (owner,
2027-01-01; `ncc ai voice set-reply tts|notification`) mutes speech
synthesis and the reply arrives as a small **notification window** instead —
same always-on-top Qt stack as the confirm popup, auto-closes after 15 s,
Esc/click closes it earlier. While open it blocks the turn worker (like TTS
playback did); busy feedback stays journal-only when speech is off.
Fail-open: without a display the journal keeps the reply.

Headless qwen (`qwen -p`) cannot show a prompt, so **without** an approval
mode every tool call is declined and the agent only talks about commands
instead of running them (measured live 2026-12-23: „Öffne Firefox" ended in a
permission-declined wall of text). The voice daemon therefore exports
`NCC_ASSISTANT_QWEN_APPROVAL_MODE` (from `voice.agent.approvalMode`, default
`"yolo"`) and the qwen harness passes it as `--approval-mode`. Tighten to
`"auto"` / `"auto-edit"` / `"default"` to restrict tool execution; `null`
omits the flag (old behaviour: tools declined headless). The transcript
confirmation popup stays the human gate for what the agent receives. The
native permission ladder (`agent.confirm`, grants) still governs the native
runtime; for external harnesses tool approval is this mode. The export is
**daemon-only** — `ncc ai agent run --harness qwen` keeps its own semantics.

Voice replies are governed by `voice.agent.responseLanguage` (default `"de"`,
`null` = no directive) the same way: the daemon exports it and the qwen harness
weaves it into the prompt as a directive — reply ONLY in that language, in 1–3
short plain sentences, because the reply is read aloud via TTS (measured
2026-12-23: an ungoverned turn answered the single word „Firefox." with a
14-minute English markdown essay that TTS then died on). The transcript itself
still reaches the harness verbatim — the directive is prompt chrome, not task
text. Daemon-only like `approvalMode`.

Speed lever: `voice.agent.model` (default `null` = qwen's configured default,
`ncc ai voice set-model NAME` to change) names a qwen provider entry for
voice turns — the daemon exports it as `NCC_VOICE_AGENT_MODEL` and the harness
passes it as `-m`. Point it at a provider that runs WITHOUT thinking: measured
2026-12-23 A/B on the same trivial turn — 24.5 s wall / 1634 output tokens
(thinking on) versus 6.5 s / 51 (thinking off). Thinking tokens are the
per-round cost driver (~8–20 s per tool round) and a voice turn runs several
rounds (one measured turn spent 141.1 s of 154.8 s in the agent stage). The
no-thinking provider entry itself lives in the host's qwen settings, outside
this repo; daemon-only like `approvalMode`.

A wake word spoken while a turn is still running follows `voice.busyPolicy`
(default `"queue"`, `ncc ai voice set-busy POLICY` to change): the command is
captured **at detection time** and processed FIFO after the current turn, with
a journal line (`Busy — Befehl eingereiht (Position n, busyPolicy=queue)`).
`"feedback"` speaks „Ich bin beschäftigt" and drops the command, `"drop"`
only logs. Measured 2026-12-23 without it: the turn ran synchronously inside
the mic loop, so every wake word during a running turn was silently swallowed
— two attempts left no trace in the journal at all. Pipeline mechanics only:
a queued command reaches the harness verbatim like any other turn (no intent
engine), and the queued turn logs a `warte` stage showing its queue wait.

The wake-word loop also keeps a ~1.5 s **pre-roll buffer**: detection fires
mid/after „Hey Jarvis", and a capture that starts at the first voice-like
frame cut the utterance beginning — a 0.9 s capture made the STT hallucinate
„Vielen Dank." (measured 2026-12-23). The pre-roll is prepended and counts as
speech, so a wake-word-only utterance yields honest audio (the wake word
itself) instead of near-silence, and the confirmation popup stays the human
gate for whether a turn proceeds at all.

Two more fixes from the same measurement: the daemon PATH now includes
`/run/current-system/sw/bin` (**daemon wrapper only** — user units carry a
minimal PATH, so the agent's shell tool died with `spawn bash ENOENT` on every
invocation and `firefox` & co. were unreachable; in the shared voice env an
early sw/bin would shadow the setuid sudo in `/run/wrappers/bin` — the store
sudo binary is mode 555 by design — breaking the management commands), and the
TTS playback timeout scales with the audio length instead of a hard 120 s.

Every turn logs per-stage timings — `Zeiten: aufnahme 2.1s · stt 1.4s ·
confirm 5.0s · agent 42.0s · tts 1.2s · gesamt 49.7s` — so a slow turn says
at a glance whether mic, gateway, popup or harness ate the time. A turn that
waited in the busy queue adds a `warte` stage (queue wait before processing).

```bash
ncc ai voice status      # daemon, gateway and agent-harness availability
ncc ai voice say TEXT    # read text aloud via TTS
ncc ai voice listen      # record → transcript → agent → spoken reply
ncc ai voice transcribe  # record → transcript only (no agent)
```

The user service `ncc-voice` (wanted by `default.target`, after
graphical-session) runs the wake-word/PTT daemon. A spoken multi-action
command like „machen Terminal bitte Sleep 20M und Systemctl suspend danach"
reaches the harness verbatim and executes like
`ncc ai agent run --harness qwen` — the host's grant/confirm ceilings apply
unchanged (see „Permission ladder"); voice never gets a path around them.

## Templates / secrets / workspaces

Workflow cards (AGENTS.md maintainer, skills maintainer, GitHub code review, …)
live under **▶ Workflows** (Companion) / Templates (full GUI). Companion runs a
**readiness** checklist first (workspaces, secrets, MCP, `git`/`uvx`/`gh`) and can
scan ~/Git, store a token, and install MCP before Configure opens.
**Run once** = params + immediate run (no timer).
**⚙ Configure** = save instance + optional recurring schedule. Frequency uses
enums: Simple / Daily at time / Weekly / Cron field pickers (Advanced raw
OnCalendar only when needed). Cards that write prose also have **Language**
(English / Deutsch / Auto — Auto keeps the language the file already uses);
generators whose output is canonical or machine-format (SPDX licenses,
`.gitignore`, CODEOWNERS, CI YAML) have none on purpose. Secrets and workspaces
are in **Settings** (or CLI). Never put tokens in `systemConfig`.

```bash
# Named secrets (0600 under ~/.config/ncc-assistant/secrets.json)
ncc-assistant secrets set github_token
ncc-assistant secrets list

# Local git roots for MCP {{workspace.path}}
# GUI: Settings → Workspaces → Add… (folder picker) or Scan ~/Git…
ncc-assistant workspaces add --id ncc --path ~/Git/NixOSControlCenter
ncc-assistant workspaces list

# Catalog + instantiate
ncc-assistant templates list
ncc-assistant templates show github-code-review
ncc-assistant templates instantiate agents-md-maintainer --from params.json --schedule
ncc-assistant templates run <instance-id>
# Creators / rulebooks: roadmap-creator, design-concept-creator, task-breakdown,
# impressum-creator, privacy-policy-creator, precommit-creator, githooks-creator,
# agents-md-creator, workspace-audit, autonomous-agent-run, autonomous-agent-ship, …

# Workspace workflow (one project first)
ncc-assistant workflow audit --workspace myapp
ncc-assistant workflow plan --workspace myapp
ncc-assistant workflow next --workspace myapp --json
ncc-assistant workflow task-start --workspace myapp
ncc-assistant workflow task-finish --workspace myapp -m "workflow: fill gap"
ncc-assistant workflow resume --workspace myapp
# merge / bump ONLY with explicit confirm:
ncc-assistant workflow merge --workspace myapp --confirm CONFIRM
ncc-assistant workflow bump --workspace myapp --confirm CONFIRM --part patch
ncc-assistant workflow status

# Digest helpers (active workspace ★) — briefing UI is template workspace-brief
ncc-assistant workflows refresh
ncc-assistant workflows tasks add "Ship docs" --priority p1
ncc-assistant workflows roadmap add "Ops cockpit" --horizon now
ncc-assistant workflows show
ncc-assistant templates show workspace-brief

# MCP with workspace / secret bind
ncc-assistant mcp-install git --workspace ncc
ncc-assistant mcp-install github --secret GITHUB_PERSONAL_ACCESS_TOKEN=github_token
```

### What a server needs to start

A marketplace template launches through a launcher the host owns: `uvx` (from `uv`) for the
git / github / fetch servers, `npx` (from node) for filesystem. `mcp-install` therefore refuses
a template whose `command` is not on PATH and writes nothing — the alternative was reporting
success, storing the resolved token, and letting a later unattended run discover that the server
could never start. The wrapper's PATH declares `uv`, `gh` and `git`; anything else is the host's
to install.

### The credential a GitHub verb carries

`workflow pr` / `merge` and the Daily digest shell out to `gh`, and a schedule has no terminal to
run `gh auth login` in. Resolution, narrowest first:

1. an ambient `GH_TOKEN` / `GITHUB_TOKEN` — the unit said so out loud (`Environment=`, or the
   account `agent.runAsUser` names); left exactly as it is;
2. the `github_token` secret (`ncc-assistant secrets set github_token`) — the same credential the
   `github` MCP template already requires;
3. neither → `gh` falls back to the login state of the account the run carries, which is the
   documented path for a run a human set up by hand.

The credential is built for one `gh` invocation and never merged into the run's own environment,
so an allowlisted shell command, the external harness or a git hook cannot inherit a GitHub
credential it was never granted. The run's audit actor names *who* the run carried; it is not a
GitHub identity — the credential above is what authenticates.

If the model list fails with **Auth failed**, update the LLM provider key (Chat
auth dialog or Settings → providers). Stale keys no longer keep an old model
selected as if the gateway still served it.

### Where LLM provider / model data lives

All under `~/.config/ncc-assistant/` (user-only, not `systemConfig`):

| File | Contents | Protection |
|------|----------|------------|
| `providers.json` | Endpoint list (e.g. old `llm.fr4iser.com`) | `0600`, **no** API keys |
| `credentials.json` | API keys per endpoint | `0600`, plaintext (needed for HTTP) |
| `preferences.json` | Last provider id + last model | `0600` |
| `secrets.json` | Agent/MCP tokens (`github_token`) | `0600`, plaintext |

**Old host still selected?** Settings → **1 · LLM providers** → Edit/Remove
`llm.fr4iser.com`, Add your current endpoint, then pick it in Chat’s provider
combo. Or delete that entry from `providers.json` / clear `last_provider_id` in
`preferences.json`.

## Chat context & compaction

Every chat surface keeps one rolling transcript, so back-and-forth keeps its
thread. What is on file is measured, not guessed: the gateway's own `usage` from
the last response is the anchor, anything appended since then is estimated
(~4 chars/token, images flat 800), plus the fixed per-request floor (system
prompt + tool schemas).

**Observe**

| Surface | Reading | Manual compaction |
|---------|---------|-------------------|
| GUI chat | `ctx 42%` chip in the chat toolbar | **Compact** button (same toolbar) |
| Companion | `ctx 42%` button under the session picker | its menu → **Compact this chat** |
| `ncc ai chat` (REPL) | `/context` | `/compact` |
| CLI | `ncc ai context show [--session ID] [--json]` | `ncc ai context compact [--session ID] [--keep N]` |

Chip semantics: `~` prefix = no real `usage` yet (pure estimate, e.g. right
after a compaction); **bold** = at/over the threshold; `ctx ?` (Companion) = the
window could not be read — the chat itself is fine. Hover for used/window, free
tokens, threshold, whether auto-compaction is on, and how the window was found.

**Window size** is discovered per `endpoint + model`: llama.cpp `/props`,
Ollama `num_ctx` (falling back to the model's trained length), `/models`
`max_model_len`. A runtime cap always wins over a trained length. When nothing
advertises one, fallback is 8192 tokens.

**Automatic compaction** (like qwen-code): before a request whose projected size
crosses the threshold, older turns are replaced by one LLM summary and the
newest turns are kept verbatim. The threshold is qwen-code's own
`computeThresholds`: **85 % of the window, capped at `window − 33 000`**
(20 000 kept for the summary output + 13 000 buffer) whenever that cap is
positive — 6 963 tokens at an 8 192 window, 167 000 at 200 000. No extra safety
buffer: the pending user message is already counted when the check runs. A hard
`context length exceeded` error from the gateway triggers the same
compact-then-retry-once path. Tool calls and their results are never split.
Each compaction is reported once per surface
(`Context compacted — ~N tokens freed`).

```nix
# systemConfig … ncc-assistant  (all values in tokens)
agent.contextWindow = null;     # null = probe the gateway; 32768 = pin it (no probe)
agent.compactThreshold = -1;    # -1 = derive like qwen-code; >0 = used as-is
agent.autoCompact = true;       # false = never compact on its own (manual only)
```

`autoCompact = false` keeps the full transcript until you compact by hand, so an
over-long prompt fails instead of losing detail. Switching provider or model
re-reads the window; `--keep N` overrides how many newest turns survive.
External harness sessions (`agent.harness = "qwen" | "dsh"`) compact inside that
tool, not here.

## Jobs / workflows / presence

```bash
ncc-assistant jobs list
ncc-assistant jobs show <id>
ncc-assistant jobs log <id>

ncc-assistant agent run --workflow health-report --dry-run
ncc-assistant agent run --workflow project-drift-audit

ncc-assistant presence status
ncc-assistant presence pause --reason "gaming"
ncc-assistant presence resume
```

## Approvals / tray / watchdogs / rollback

Agent write/rebuild prompts show a desktop notification with **Allow / Block / Wait**
buttons (`notify-send --action`). You can also decide via CLI or tray:

```bash
ncc-assistant approve list
ncc-assistant approve allow <id>
ncc-assistant approve block <id>

ncc-assistant tray                 # or ncc-assistant-tray (presence when Companion closed)
ncc-assistant watchdog list
ncc-assistant watchdog fire rebuild-failed --force
ncc-assistant rollback
```

## Knowledge / export / eval / red-team

```bash
ncc-assistant knowledge sync --note "my note"
ncc-assistant export session <id> -o out.md
ncc-assistant export job <id>
ncc-assistant export latest --kind session
ncc-assistant eval run
ncc-assistant red-team
ncc-assistant serve-openapi --port 8765
```

## MCP (three layers — easy to confuse)

| Layer | Direction | Where | Companion UI |
|-------|-----------|--------|--------------|
| **NCC MCP server** | NCC → Cursor / Claude / qwen / dsh | `ncc-assistant-mcp` | **Inject NCC MCP into qwen/dsh** |
| **Marketplace / client MCPs** | External servers → NCC (client) | `~/.config/ncc-assistant/mcp-servers.json` | **Installed** + **Catalog** |
| **Harness-native MCPs** | Whatever qwen/dsh already have | `~/.qwen/settings.json` etc. | Not listed here (only NCC inject) |

**Catalog** ships templates under `templates/mcp/` (`git`, `github`, `filesystem`, `fetch`).
Install copies into `mcp-servers.json`. **Toggle** = enable/disable that entry;
**Remove** = delete it. Names like `git-aboutME` are *your* installed server ids
(not the catalog template name).

```bash
ncc ai mcp
# or
ncc-assistant-mcp
```

```json
{
  "mcpServers": {
    "ncc-assistant": {
      "command": "ncc-assistant-mcp",
      "args": []
    }
  }
}
```

`mcpAllowWrite` defaults to **false**. `apply_system` needs `allowRebuild` and
`confirm: "CONFIRM"`.

## Built-in tools (selection)

| Tool | Purpose |
|------|---------|
| `list_modules` | Registry listing |
| `read_module_config` | Read via config facade |
| `search_knowledge` | Knowledge + user overlay |
| `explain_path` | Path + registry + current config |
| `propose_config_patch` | Diff only |
| `apply_module_config` | Write (confirm) |
| `validate_config` | Parse-check Nix fragment |
| `apply_system` | Rebuild (guarded + optional preflight) |
| `run_preflight` | Prebuild script |
| `config_health_report` | Drift / health |
| `portfolio_drift_report` | Local project portfolio: folder vs remote vs registry |
| `list_config_backups` / `list_boot_generations` | Rollback guidance |
| `ask_user` | Ask the human a question (options → chips) |
| `memory_*` | Durable notes |

### `ask_user` — the model asks instead of guessing

One tool, one card: question, short header and up to four options render where the chat
runs, and what you pick comes back to the model as the tool result.

| Surface | How you answer |
|---------|----------------|
| Companion / GUI | Option chips on the card; the free-text row always works; `Skip` = no answer |
| `ncc ai` (REPL) | Numbered options on stdin — `2`, or `1,2` when `multi_select`; other text goes verbatim, Enter skips |
| MCP / agent runs / schedules | No interactive surface → `{"ok": false, "error": "No interactive surface…"}` |

- The card is shown **before** the tool waits, so chips are live the moment the model asks.
- A question waits at most **600 s**; on timeout or `Skip` the tool returns `answered: false`
  plus a note not to ask again, so the run continues on stated assumptions instead of looping.
- `multi_select: true` collects every checked chip and is answered with `Send` (or `Enter`).
- A reloaded companion chat shows the question with the answer that was given; that card is
  closed — its worker is gone, so nothing could receive an answer any more.
- Questions only, never write approval: `apply_module_config` / `apply_system` still go
  through the confirm path, so a question can't stack a second prompt onto a write.

## Safety

- Kill-switch: `~/.config/ncc-assistant/DISABLE`
- Presence `paused` blocks mutating tools; schedules skip when paused
- Notification decisions timeout → `block` by default (`onTimeout`)
- Shell tools need `tools.allowShell` **and** a non-empty `tools.shellAllowlist`. An empty
  allowlist denies every command — enabling the shell is not a licence for any command.
- Written `0600`: `secrets.json`, `mcp-servers.json` (resolved tokens), `workspaces.json`,
  `approvals/*`, `audit.jsonl`
- State that would grow forever is pruned before each agent run, or on demand:

```bash
ncc ai maintenance run [--json]     # = ncc-assistant maintenance run
```

Keeps the newest 50 finished jobs (30 days max), the last 5000 `audit.jsonl` lines, and
deletes decided approvals older than 7 days. Running/pending jobs and undecided approvals
are never touched.

## Debug

```bash
ncc-assistant tools
ncc-assistant tool list_modules --args '{}'
ncc-assistant tool search_knowledge --args '{"query":"ncc","limit":3}'
```
