"""Voice daemon main loop: trigger → record → STT → assistant agent → TTS.

Run as the ``ncc-voice`` systemd **user** service (ncc-assistant voice.nix).
The PTT engine serves a Unix socket that ``ncc ai voice listen`` / a hotkey
talks to; the openWakeWord engine listens on the microphone instead. The brain
is the assistant agent runtime (``agent_bridge``) — a voice turn is the
harness's turn, not a rule-engine lookup.
"""

from __future__ import annotations

import sys
import time
import traceback

from . import agent_bridge, audio, confirm, stt, tts, wakeword
from .config import VoiceConfig


class PipelineResult:
    def __init__(
        self,
        transcript: str = "",
        harness: str = "",
        reply: str = "",
        error: str = "",
        spoken: bool = False,
        timings: dict[str, float] | None = None,
    ) -> None:
        self.transcript = transcript
        self.harness = harness
        self.reply = reply
        self.error = error
        self.spoken = spoken
        #: Per-stage wall-clock seconds (aufnahme/stt/confirm/agent/tts/gesamt).
        self.timings: dict[str, float] = timings if timings is not None else {}

    def format(self) -> str:
        parts = [f"Transkript: {self.transcript or '(leer)'}"]
        if self.harness:
            parts.append(f"Agent: {self.harness}")
        if self.reply:
            parts.append(f"Antwort: {self.reply}")
        if self.error:
            parts.append(f"Fehler: {self.error}")
        if not self.reply and not self.error:
            parts.append("Antwort: keine")
        if self.timings:
            parts.append(
                "Zeiten: "
                + " · ".join(f"{stage} {secs:.1f}s" for stage, secs in self.timings.items())
            )
        return "\n".join(parts)


def run_turn(cfg: VoiceConfig, with_agent: bool = True) -> PipelineResult:
    """One voice turn: record → STT → (agent turn → speak the reply).

    Raises only on STT failure (caller decides). Every stage is timed into
    ``result.timings`` so the turn log answers "was hat wie lange gedauert".
    """
    result = PipelineResult()
    started = time.monotonic()
    stage = started

    wav = audio.record_until_silence(cfg)
    result.timings["aufnahme"] = time.monotonic() - stage
    stage = time.monotonic()

    transcript = stt.transcribe(wav, cfg)
    result.transcript = transcript
    result.timings["stt"] = time.monotonic() - stage
    if not with_agent:
        result.timings["gesamt"] = time.monotonic() - started
        return result

    # Confirmation popup (voice.confirm): show the transcript editable before it
    # goes to the agent, so an STT mishearing can be corrected — or the turn
    # cancelled. Fail-open: with no display, confirm_transcript returns the
    # original transcript and the turn proceeds as before.
    stage = time.monotonic()
    transcript, confirmed = confirm.confirm_transcript(transcript, cfg)
    result.transcript = transcript
    result.timings["confirm"] = time.monotonic() - stage
    if not confirmed:
        result.timings["gesamt"] = time.monotonic() - started
        return result  # user cancelled — discard (no agent call, no TTS)

    result.harness = cfg.agent_harness or "auto"
    stage = time.monotonic()
    reply, error = agent_bridge.run_agent_turn(transcript, cfg.agent_harness)
    result.timings["agent"] = time.monotonic() - stage
    result.reply = reply
    result.error = error
    stage = time.monotonic()
    _speak_quietly(reply or error or "Keine Antwort vom Agenten.", cfg, result)
    result.timings["tts"] = time.monotonic() - stage
    result.timings["gesamt"] = time.monotonic() - started
    return result


def _speak_quietly(text: str, cfg: VoiceConfig, result: PipelineResult) -> None:
    try:
        tts.speak(text, cfg)
        result.spoken = True
    except Exception as exc:  # noqa: BLE001 — TTS is best effort
        print(f"[ncc-voice] TTS übersprungen: {exc}", file=sys.stderr)


def main() -> int:
    cfg = VoiceConfig.from_env()
    print(
        f"[ncc-voice] Daemon startet — Engine: {cfg.wake_word_engine}, "
        f"Agent: {cfg.agent_harness or 'auto'}",
        file=sys.stderr,
    )

    if cfg.wake_word_engine == "openwakeword":
        try:
            wakeword.run_openwakeword(cfg, lambda: _safe_turn(cfg))
        except wakeword.WakeWordUnavailable as exc:
            print(f"[ncc-voice] {exc}", file=sys.stderr)
            return 1
        return 0

    def handle(command: str) -> str:
        if command.startswith("listen"):
            return run_turn(cfg, with_agent=True).format()
        if command == "transcribe":
            return run_turn(cfg, with_agent=False).format()
        if command == "ping":
            return "pong"
        return f"FEHLER: unbefehl {command!r}"

    try:
        wakeword.serve(cfg.socket_path, handle)
    except KeyboardInterrupt:
        pass
    return 0


def _safe_turn(cfg: VoiceConfig) -> None:
    try:
        result = run_turn(cfg, with_agent=True)
        print(f"[ncc-voice] {result.format()}", file=sys.stderr)
    except Exception:  # noqa: BLE001 — keep the wake-word loop alive
        traceback.print_exc(file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())