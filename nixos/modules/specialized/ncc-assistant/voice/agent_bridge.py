"""Voice → ncc-assistant agent runtime: transcript in, spoken reply out.

The agent runtime IS the brain — there is no separate intent engine. Harness
selection follows the assistant's own rules (``harness.resolve``); external
harnesses (qwen/dsh) run exactly the turn ``ncc ai agent run --harness …``
runs, so the host's grant/confirm ceilings apply unchanged.
"""

from __future__ import annotations

_VALID_HARNESSES = ("native", "qwen", "dsh")


def resolve_name(harness: str | None) -> str:
    """Configured harness first, then the assistant's own resolution."""
    name = (harness or "").strip().lower()
    if name in _VALID_HARNESSES:
        return name
    from harness import resolve_harness_name

    return resolve_harness_name()


def run_agent_turn(transcript: str, harness: str | None = None) -> tuple[str, str]:
    """One agent turn. Returns ``(reply, error)``; turn errors come back as text.

    The last ``assistant`` event wins (harnesses may stream deltas plus a
    final result message); an ``error`` event is kept beside it so the daemon
    can speak what went wrong instead of silence.
    """
    from core.policy.auth import with_cached_credentials
    from core.runtime.capacity import CapacityError, capacity_slot
    from core.store.config import Settings

    name = resolve_name(harness)
    settings = with_cached_credentials(Settings.from_env(client_mode="chat"))
    reply = ""
    error = ""
    try:
        with capacity_slot(f"agent:{name}"):
            if name != "native":
                from harness import get_harness

                events = get_harness(name).send(transcript)
            else:
                from core.runtime.agent import run_agent

                events = run_agent(transcript, settings)
            for event in events:
                kind = event.get("kind")
                if kind == "assistant":
                    text = str(event.get("text") or "").strip()
                    if text:
                        reply = text
                elif kind == "error":
                    error = str(event.get("text") or "")
    except CapacityError as exc:
        error = f"Agent-Auslastung: {exc}"
    except Exception as exc:  # noqa: BLE001 — one bad turn must not kill the daemon
        error = f"Agent-Fehler: {exc}"
    return reply, error


def harness_status(harness: str | None = None) -> tuple[str, bool, str]:
    """(name, available, detail) — for ``ncc ai voice status``."""
    from harness import get_harness

    name = resolve_name(harness)
    info = get_harness(name).probe()
    return info.name, info.available, info.detail