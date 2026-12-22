"""Voice daemon main loop: trigger → record → STT → intent → action → TTS.

Run as the ``ncc-voice`` systemd **user** service (module config.nix). The PTT
engine serves a Unix socket that ``ncc voice listen`` / a hotkey talks to; the
openWakeWord engine listens on the microphone instead.
"""

from __future__ import annotations

import sys
import traceback

from . import actions, audio, stt, tts, wakeword
from .allowlist import ActionPlan, match_allowlist
from .config import VoiceConfig
from .duration import fold
from .intents import parse


class PipelineResult:
    def __init__(
        self,
        transcript: str = "",
        intent_kind: str = "unknown",
        label: str = "",
        executed: bool = False,
        rc: int | None = None,
        reply: str = "",
    ) -> None:
        self.transcript = transcript
        self.intent_kind = intent_kind
        self.label = label
        self.executed = executed
        self.rc = rc
        self.reply = reply

    def format(self) -> str:
        parts = [f"Transkript: {self.transcript or '(leer)'}"]
        if self.label:
            state = "ausgeführt" if self.executed else "nicht ausgeführt"
            parts.append(f"Aktion: {self.label} ({state}, rc={self.rc})")
        else:
            parts.append("Aktion: keine")
        parts.append(f"Antwort: {self.reply}")
        return "\n".join(parts)


def resolve_plan(intent, transcript: str, cfg: VoiceConfig) -> ActionPlan | None:
    """Built-ins first, then the declarative allowlist (phrase match)."""
    plan = actions.builtin_plan(intent, cfg)
    if plan is not None:
        return plan
    if intent.kind == "launch":
        folded = fold(transcript)
        plan = match_allowlist(folded, cfg.actions, seconds=intent.seconds)
        if plan is not None:
            return plan
        # Also try the launch target alone ("starte wow" vs phrase "wow").
        return match_allowlist(fold(intent.target), cfg.actions, seconds=intent.seconds)
    return match_allowlist(fold(transcript), cfg.actions, seconds=intent.seconds)


def run_pipeline(cfg: VoiceConfig, exec_action: bool = True) -> PipelineResult:
    """One full voice turn. Raises only on STT failure (caller decides)."""
    wav = audio.record_until_silence(cfg)
    transcript = stt.transcribe(wav, cfg)
    intent = parse(transcript)
    plan = resolve_plan(intent, transcript, cfg)

    result = PipelineResult(
        transcript=transcript, intent_kind=intent.kind, label=plan.label if plan else ""
    )
    if plan is not None and exec_action:
        try:
            completed = actions.run_plan(plan)
            result.executed = True
            result.rc = completed.returncode
        except Exception as exc:  # noqa: BLE001 — one bad action must not kill the daemon
            result.rc = -1
            result.reply = f"Aktion fehlgeschlagen: {exc}"
            _speak_quietly(result.reply, cfg)
            return result
    result.reply = actions.reply_text(intent, plan, result.executed, result.rc)
    _speak_quietly(result.reply, cfg)
    return result


def _speak_quietly(text: str, cfg: VoiceConfig) -> None:
    try:
        tts.speak(text, cfg)
    except Exception as exc:  # noqa: BLE001 — TTS is best effort
        print(f"[ncc-voice] TTS übersprungen: {exc}", file=sys.stderr)


def main() -> int:
    cfg = VoiceConfig.from_env()
    print(f"[ncc-voice] Daemon startet — Engine: {cfg.wake_word_engine}", file=sys.stderr)

    if cfg.wake_word_engine == "openwakeword":
        try:
            wakeword.run_openwakeword(cfg, lambda: _safe_pipeline(cfg, True))
        except wakeword.WakeWordUnavailable as exc:
            print(f"[ncc-voice] {exc}", file=sys.stderr)
            return 1
        return 0

    def handle(command: str) -> str:
        if command.startswith("listen"):
            result = run_pipeline(cfg, exec_action="--no-exec" not in command)
            return result.format()
        if command == "transcribe":
            result = run_pipeline(cfg, exec_action=False)
            return result.format()
        if command == "ping":
            return "pong"
        return f"FEHLER: unbefehl {command!r}"

    try:
        wakeword.serve(cfg.socket_path, handle)
    except KeyboardInterrupt:
        pass
    return 0


def _safe_pipeline(cfg: VoiceConfig, exec_action: bool) -> None:
    try:
        result = run_pipeline(cfg, exec_action=exec_action)
        print(f"[ncc-voice] {result.format()}", file=sys.stderr)
    except Exception:  # noqa: BLE001 — keep the wake-word loop alive
        traceback.print_exc(file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())