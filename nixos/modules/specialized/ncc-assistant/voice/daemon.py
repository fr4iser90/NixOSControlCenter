"""Voice daemon main loop: trigger → record → STT → assistant agent → TTS.

Run as the ``ncc-voice`` systemd **user** service (ncc-assistant voice.nix).
The PTT engine serves a Unix socket that ``ncc ai voice listen`` / a hotkey
talks to; the openWakeWord engine listens on the microphone instead. The brain
is the assistant agent runtime (``agent_bridge``) — a voice turn is the
harness's turn, not a rule-engine lookup.
"""

from __future__ import annotations

import queue
import sys
import threading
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
        cancelled: bool = False,
        timings: dict[str, float] | None = None,
    ) -> None:
        self.transcript = transcript
        self.harness = harness
        self.reply = reply
        self.error = error
        self.spoken = spoken
        #: True when the user cancelled in the confirm popup (turn discarded).
        self.cancelled = cancelled
        #: Per-stage wall-clock seconds (aufnahme/warte/stt/confirm/agent/tts/gesamt).
        self.timings: dict[str, float] = timings if timings is not None else {}

    def format(self) -> str:
        parts = [f"Transkript: {self.transcript or '(leer)'}"]
        if self.cancelled:
            # Explicit journal line: a cancelled turn must be recognisable as
            # cancelled — on 2026-12-23 an "Antwort: keine" cancel log was
            # read as "he answered although I clicked cancel" (the answer came
            # from a DIFFERENT, later wake word).
            parts.append("Abbruch: vom Nutzer verworfen — kein Agent-Aufruf, keine TTS.")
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
    started = time.monotonic()
    wav = audio.record_until_silence(cfg)
    capture_secs = time.monotonic() - started
    return _turn_from_wav(cfg, wav, started, capture_secs, with_agent=with_agent)


def _turn_from_wav(
    cfg: VoiceConfig,
    wav: bytes,
    wake_time: float,
    capture_secs: float,
    with_agent: bool = True,
) -> PipelineResult:
    """STT → (confirm → agent → TTS) for an already-captured recording.

    ``wake_time``/``capture_secs`` are measured by the detection thread — the
    wake loop captures the command AT DETECTION TIME (it was spoken then; a
    turn that starts later from the queue would otherwise record later
    speech). ``warte`` shows how long the turn waited in the busy queue.
    Raises only on STT failure (caller decides).
    """
    result = PipelineResult()
    result.timings["aufnahme"] = capture_secs
    waited = time.monotonic() - wake_time - capture_secs
    if waited > 0.05:
        result.timings["warte"] = waited
    stage = time.monotonic()

    transcript = stt.transcribe(wav, cfg)
    result.transcript = transcript
    result.timings["stt"] = time.monotonic() - stage
    if not with_agent:
        result.timings["gesamt"] = time.monotonic() - wake_time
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
        result.cancelled = True
        result.timings["gesamt"] = time.monotonic() - wake_time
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
    result.timings["gesamt"] = time.monotonic() - wake_time
    return result


def _busy_action(busy: bool, policy: str) -> str:
    """Wake-path decision for one detection: ``capture`` | ``feedback`` | ``drop``.

    Idle detections always capture. While a turn runs, ``voice.busyPolicy``
    decides: "queue" captures too (the worker processes it FIFO after the
    current turn — the default), "feedback" speaks a busy notice and drops,
    "drop" only logs. Pipeline mechanics only — no command interpretation.
    """
    if not busy:
        return "capture"
    if policy == "feedback":
        return "feedback"
    if policy == "drop":
        return "drop"
    return "capture"  # "queue" (default)


def _speak_quietly(text: str, cfg: VoiceConfig, result: PipelineResult) -> None:
    if not getattr(cfg, "tts_enable", True):
        # voice.tts.enable = false (owner, 2027-01-01): the reply arrives as a
        # notification window instead of speech. Runs on the worker (main)
        # thread — the same thread the confirm popup lives on. Fail-open
        # inside confirm: no display → journal only.
        confirm.show_notification(text, cfg)
        return
    try:
        tts.speak(text, cfg)
        result.spoken = True
    except Exception as exc:  # noqa: BLE001 — TTS is best effort
        print(f"[ncc-voice] TTS übersprungen: {exc}", file=sys.stderr)


def _run_wakeword_mode(cfg: VoiceConfig) -> int:
    """Wake-word daemon: detection thread captures, main thread runs turns.

    The old shape ran the turn synchronously inside the detection loop, so
    every wake word during a running turn was silently swallowed — no log
    line, no popup (measured 2026-12-23: two wake attempts left no trace at
    all while a 58.9 s turn ran). Now detection keeps running, and the
    command is captured AT DETECTION TIME (it was spoken then); the worker
    applies ``voice.busyPolicy`` for wakes seen while a turn runs. Qt (the
    confirm popup) must live on the main thread — that is where the worker
    runs. A dead detection thread puts a ``None`` sentinel so the worker
    exits instead of hanging on an empty queue.
    """
    pending: "queue.Queue" = queue.Queue()
    processing = threading.Event()

    def on_detection(preroll: list[bytes]) -> None:
        # Runs on the detection thread.
        wake_time = time.monotonic()
        busy = processing.is_set()
        action = _busy_action(busy, cfg.busy_policy)
        if action == "drop":
            print(
                "[ncc-voice] Busy — Wake-Word verworfen (busyPolicy=drop).",
                file=sys.stderr,
            )
            return
        if action == "feedback":
            if getattr(cfg, "tts_enable", True):
                print(
                    "[ncc-voice] Busy — Wake-Word ignoriert, Feedback gesprochen "
                    "(busyPolicy=feedback).",
                    file=sys.stderr,
                )
                try:
                    tts.speak("Ich bin beschäftigt. Ein Moment bitte.", cfg)
                except Exception as exc:  # noqa: BLE001 — feedback is best effort
                    print(f"[ncc-voice] Busy-Feedback übersprungen: {exc}", file=sys.stderr)
            else:
                # tts aus: KEIN Qt-Fenster vom Detection-Thread (Qt lebt im
                # Haupt-Thread) — die Journal-Zeile ist das Feedback.
                print(
                    "[ncc-voice] Busy — Wake-Word ignoriert (busyPolicy=feedback, "
                    "tts aus).",
                    file=sys.stderr,
                )
            return
        # "queue" (also when idle): capture now — the command was spoken now.
        stage = time.monotonic()
        try:
            wav = audio.record_until_silence(cfg, pre_roll=preroll)
        except Exception as exc:  # noqa: BLE001 — keep the detection loop alive
            print(
                f"[ncc-voice] Aufnahme nach Wake-Word fehlgeschlagen: {exc}",
                file=sys.stderr,
            )
            return
        capture_secs = time.monotonic() - stage
        pending.put((wav, wake_time, capture_secs))
        if busy:
            print(
                f"[ncc-voice] Busy — Befehl eingereiht (Position {pending.qsize()}, "
                "busyPolicy=queue).",
                file=sys.stderr,
            )

    def detection() -> None:
        try:
            wakeword.run_openwakeword(cfg, on_detection)
        except wakeword.WakeWordUnavailable as exc:
            print(f"[ncc-voice] {exc}", file=sys.stderr)
        except Exception:  # noqa: BLE001 — report, then let the worker exit
            traceback.print_exc(file=sys.stderr)
        finally:
            pending.put(None)  # sentinel: detection died — worker must exit

    def worker() -> int:
        while True:
            item = pending.get()
            if item is None:
                return 1
            wav, wake_time, capture_secs = item
            processing.set()
            try:
                result = _turn_from_wav(cfg, wav, wake_time, capture_secs)
                print(f"[ncc-voice] {result.format()}", file=sys.stderr)
            except Exception:  # noqa: BLE001 — keep the daemon alive
                traceback.print_exc(file=sys.stderr)
            finally:
                processing.clear()

    thread = threading.Thread(target=detection, name="ncc-voice-wake", daemon=True)
    thread.start()
    try:
        return worker()
    except KeyboardInterrupt:
        return 0


def main() -> int:
    cfg = VoiceConfig.from_env()
    print(
        f"[ncc-voice] Daemon startet — Engine: {cfg.wake_word_engine}, "
        f"Agent: {cfg.agent_harness or 'auto'}",
        file=sys.stderr,
    )

    if cfg.wake_word_engine == "openwakeword":
        return _run_wakeword_mode(cfg)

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


if __name__ == "__main__":
    raise SystemExit(main())