"""Built-in action executors + the single argv runner. Stdlib only.

Built-ins cover timer / timer-cancel / volume / mute. Binary paths come from
the config (Nix bakes absolute store paths — user units have a minimal PATH).
Everything runs via subprocess without a shell.
"""

from __future__ import annotations

import subprocess

from .allowlist import ActionPlan
from .config import VoiceConfig
from .duration import humanize_seconds
from .intents import Intent

# Fixed transient unit name so "timer abbrechen" can find what it started.
TIMER_UNIT = "ncc-voice-timer"

VOLUME_STEP = "5%+"
VOLUME_STEP_DOWN = "5%-"
SINK = "@DEFAULT_AUDIO_SINK@"


def builtin_plan(intent: Intent, cfg: VoiceConfig) -> ActionPlan | None:
    """Map a built-in intent onto a concrete argv plan (None when not built-in)."""
    bins = cfg.bins
    if intent.kind == "timer":
        if intent.seconds is None or intent.seconds <= 0:
            return None
        return ActionPlan(
            argv=[
                bins["systemd_run"],
                "--user",
                f"--on-active={int(intent.seconds)}",
                f"--unit={TIMER_UNIT}",
                bins["notify_send"],
                "NCC Voice-Timer",
                f"Timer abgelaufen ({humanize_seconds(int(intent.seconds))})",
            ],
            label="timer",
            source="builtin",
        )
    if intent.kind == "timer_cancel":
        return ActionPlan(
            argv=[
                bins["systemctl"],
                "--user",
                "stop",
                f"{TIMER_UNIT}.timer",
                f"{TIMER_UNIT}.service",
            ],
            label="timer_cancel",
            source="builtin",
        )
    if intent.kind == "volume_up":
        return ActionPlan(
            argv=[bins["wpctl"], "set-volume", SINK, VOLUME_STEP],
            label="volume_up",
            source="builtin",
        )
    if intent.kind == "volume_down":
        return ActionPlan(
            argv=[bins["wpctl"], "set-volume", SINK, VOLUME_STEP_DOWN],
            label="volume_down",
            source="builtin",
        )
    if intent.kind in ("mute", "unmute"):
        return ActionPlan(
            argv=[bins["wpctl"], "set-mute", SINK, "toggle"],
            label=intent.kind,
            source="builtin",
        )
    return None


def run_plan(plan: ActionPlan, timeout: int = 60) -> subprocess.CompletedProcess:
    """Execute a plan — argv list, no shell, captured output."""
    return subprocess.run(
        plan.argv,
        check=False,
        timeout=timeout,
        capture_output=True,
        text=True,
    )


def reply_text(
    intent: Intent, plan: ActionPlan | None, executed: bool, rc: int | None
) -> str:
    """German spoken confirmation for TTS — short by design."""
    if plan is None:
        if intent.kind == "unknown":
            return "Befehl nicht verstanden."
        return "Diese Aktion ist nicht freigegeben."
    prefix = "" if (not executed or rc == 0) else "Aktion fehlgeschlagen: "
    if intent.kind == "timer" and intent.seconds:
        return prefix + f"Timer für {humanize_seconds(int(intent.seconds))} gestellt."
    if intent.kind == "timer_cancel":
        return prefix + ("Timer abgebrochen." if ok else "Kein aktiver Timer gefunden.")
    if intent.kind == "volume_up":
        return prefix + "Lauter."
    if intent.kind == "volume_down":
        return prefix + "Leiser."
    if intent.kind == "mute":
        return prefix + "Stumm geschaltet."
    if intent.kind == "unmute":
        return prefix + "Ton an."
    if intent.kind == "launch":
        return prefix + f"Öffne {intent.target}."
    return prefix + "Erledigt."