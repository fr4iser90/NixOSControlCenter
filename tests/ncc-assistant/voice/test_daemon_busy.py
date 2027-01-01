"""Busy-window behaviour of the wake-word daemon (fakes only, no hardware).

Regression witness (measured 2026-12-23): the old daemon ran the turn
SYNCHRONOUSLY inside the mic loop (``on_detection()`` blocked
``run_openwakeword``), so every wake word during a running turn was silently
swallowed — two attempts left no journal line at all while a 58.9 s turn ran.
Detection now runs in a thread; the worker applies ``voice.busyPolicy``
(queue = default: capture at detection time, process FIFO, journal line).
Pipeline mechanics only — a queued command reaches the harness verbatim.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "nixos/modules/specialized/ncc-assistant"
)
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

from voice import daemon  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402


class BusyActionTests(unittest.TestCase):
    def test_idle_always_captures(self):
        for policy in ("queue", "feedback", "drop"):
            self.assertEqual(daemon._busy_action(False, policy), "capture")

    def test_busy_queue_captures(self):
        self.assertEqual(daemon._busy_action(True, "queue"), "capture")

    def test_busy_feedback(self):
        self.assertEqual(daemon._busy_action(True, "feedback"), "feedback")

    def test_busy_drop(self):
        self.assertEqual(daemon._busy_action(True, "drop"), "drop")

    def test_unknown_policy_never_loses_a_command(self):
        # "queue" ist der Default-Fallback: ein unbekannter Wert darf einen
        # Befehl nicht verwerfen (config.py validiert ohnehin schon).
        self.assertEqual(daemon._busy_action(True, "irgendwas"), "capture")


class TurnFromWavTimingTests(unittest.TestCase):
    def setUp(self):
        self.cfg = VoiceConfig.from_env({})
        self._saved = {
            "transcribe": daemon.stt.transcribe,
            "confirm": daemon.confirm.confirm_transcript,
            "agent": daemon.agent_bridge.run_agent_turn,
            "speak": daemon._speak_quietly,
        }
        daemon.stt.transcribe = lambda wav, cfg: "öffne firefox"
        daemon.confirm.confirm_transcript = lambda t, c: (t, True)
        daemon.agent_bridge.run_agent_turn = lambda t, h: ("okay", "")
        daemon._speak_quietly = lambda *a, **k: None

    def tearDown(self):
        daemon.stt.transcribe = self._saved["transcribe"]
        daemon.confirm.confirm_transcript = self._saved["confirm"]
        daemon.agent_bridge.run_agent_turn = self._saved["agent"]
        daemon._speak_quietly = self._saved["speak"]

    def test_queued_turn_reports_warte_and_aufnahme(self):
        # Ein Turn, der 10 s nach dem Wake started und 2 saufnahme brauchte,
        # hat ~8 s in der Busy-Warteschlange gestanden — sichtbar im Journal.
        wake_time = time.monotonic() - 10.0
        result = daemon._turn_from_wav(self.cfg, b"wav", wake_time, 2.0)
        self.assertEqual(result.timings["aufnahme"], 2.0)
        self.assertGreater(result.timings["warte"], 7.0)
        self.assertLess(result.timings["warte"], 9.5)
        self.assertGreaterEqual(result.timings["gesamt"], result.timings["warte"])

    def test_immediate_turn_has_no_warte(self):
        result = daemon._turn_from_wav(self.cfg, b"wav", time.monotonic(), 0.001)
        self.assertNotIn("warte", result.timings)

    def test_cancel_marks_result_and_log(self):
        daemon.confirm.confirm_transcript = lambda t, c: (t, False)
        result = daemon._turn_from_wav(self.cfg, b"wav", time.monotonic(), 0.0)
        self.assertTrue(result.cancelled)
        self.assertNotIn("agent", result.timings)
        # Ein abgebrochener Turn muss sich im Journal als Abbruch
        # erkennen lassen — "Antwort: keine" allein wurde 2026-12-23 als
        # "er hat trotzdem geantwortet" missverstanden.
        self.assertIn("Abbruch", result.format())


class WakeWordModeQueueTests(unittest.TestCase):
    def setUp(self):
        self.cfg = VoiceConfig.from_env({})
        self._saved = {
            "oww": daemon.wakeword.run_openwakeword,
            "record": daemon.audio.record_until_silence,
            "transcribe": daemon.stt.transcribe,
            "confirm": daemon.confirm.confirm_transcript,
            "agent": daemon.agent_bridge.run_agent_turn,
            "speak": daemon._speak_quietly,
            "tts": daemon.tts.speak,
        }
        daemon.audio.record_until_silence = lambda cfg, pre_roll=None: b"RIFFfakewav"
        daemon.confirm.confirm_transcript = lambda t, c: (t, True)
        daemon._speak_quietly = lambda *a, **k: None
        daemon.tts.speak = lambda *a, **k: None

    def tearDown(self):
        daemon.wakeword.run_openwakeword = self._saved["oww"]
        daemon.audio.record_until_silence = self._saved["record"]
        daemon.stt.transcribe = self._saved["transcribe"]
        daemon.confirm.confirm_transcript = self._saved["confirm"]
        daemon.agent_bridge.run_agent_turn = self._saved["agent"]
        daemon._speak_quietly = self._saved["speak"]
        daemon.tts.speak = self._saved["tts"]

    def _record_stages(self, transcripts):
        """stt/agent stubs that record calls and hand out scripted transcripts."""
        it = iter(transcripts)
        stt_calls: list = []
        agent_calls: list = []
        daemon.stt.transcribe = lambda wav, cfg: (
            stt_calls.append(wav), next(it)
        )[1]

        def agent(transcript, harness):
            agent_calls.append(transcript)
            if transcript == "erst":
                time.sleep(0.3)  # turn 1 läuft, als wake 2 eintrifft
            return ("okay", "")

        daemon.agent_bridge.run_agent_turn = agent
        return stt_calls, agent_calls

    def test_wake_during_busy_is_queued_and_processed_after(self):
        # Der Kern-Regressionstest: Wake 2 kommt, während Turn 1 im Agent-
        # Fenster steht → capturing JETZT (Detection-Zeit), FIFO danach.
        stt_calls, agent_calls = self._record_stages(["erst", "zweit"])

        def fake_oww(cfg, on_detection):
            on_detection([b"pre-roll"])  # wake 1 → worker startet Turn 1
            time.sleep(0.15)             # Turn 1 ist jetzt im Agent-Stage
            on_detection([b"pre-roll"])  # wake 2 → busy → eingereiht
            # return → Sentinel → Worker exitet NACH Turn 2 (FIFO)

        daemon.wakeword.run_openwakeword = fake_oww
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = daemon._run_wakeword_mode(self.cfg)

        self.assertEqual(rc, 1)  # Sentinel = Detection-Thread beendet
        self.assertEqual(len(stt_calls), 2)
        self.assertEqual(agent_calls, ["erst", "zweit"])
        self.assertIn("eingereiht", err.getvalue())
        self.assertIn("Position 1", err.getvalue())

    def test_feedback_policy_speaks_and_drops(self):
        cfg = dataclasses.replace(self.cfg, busy_policy="feedback")
        stt_calls, _agent_calls = self._record_stages(["erst"])
        spoke: list = []
        daemon.tts.speak = lambda text, c: spoke.append(text)

        def fake_oww(cfg, on_detection):
            on_detection([b"pre-roll"])
            time.sleep(0.15)
            on_detection([b"pre-roll"])  # busy → Feedback, Befehl verworfen

        daemon.wakeword.run_openwakeword = fake_oww
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = daemon._run_wakeword_mode(cfg)

        self.assertEqual(rc, 1)
        self.assertEqual(len(stt_calls), 1)  # wake 2 wurde NICHT verarbeitet
        self.assertEqual(len(spoke), 1)
        self.assertIn("beschäftigt", spoke[0])
        self.assertIn("busyPolicy=feedback", err.getvalue())

    def test_drop_policy_logs_only(self):
        cfg = dataclasses.replace(self.cfg, busy_policy="drop")
        stt_calls, _agent_calls = self._record_stages(["erst"])
        spoke: list = []
        daemon.tts.speak = lambda text, c: spoke.append(text)

        def fake_oww(cfg, on_detection):
            on_detection([b"pre-roll"])
            time.sleep(0.15)
            on_detection([b"pre-roll"])  # busy → nur Log-Zeile

        daemon.wakeword.run_openwakeword = fake_oww
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = daemon._run_wakeword_mode(cfg)

        self.assertEqual(rc, 1)
        self.assertEqual(len(stt_calls), 1)
        self.assertEqual(spoke, [])  # kein Feedback-TTS bei drop
        self.assertIn("verworfen", err.getvalue())
        self.assertIn("busyPolicy=drop", err.getvalue())

    def test_capture_failure_keeps_daemon_alive(self):
        # Aufnahme-Fehler (Mikrofon+Wackelle) dürfen den Worker nicht killen:
        # der nächste Wake wird weiterhin verarbeitet.
        stt_calls, _agent_calls = self._record_stages(["erstr"])
        attempts = {"n": 0}

        def flaky_record(cfg, pre_roll=None):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("Mikrofon weg")
            return b"RIFFfakewav"

        daemon.audio.record_until_silence = flaky_record

        def fake_oww(cfg, on_detection):
            on_detection([b"pre-roll"])  # Capture fällt aus → Log, kein Crash
            on_detection([b"pre-roll"])  # zweiter Wake → normaler Turn
            # (kein busy-Race nötig: beide Detections laufen sequenziell)

        daemon.wakeword.run_openwakeword = fake_oww
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = daemon._run_wakeword_mode(self.cfg)

        self.assertEqual(rc, 1)
        self.assertIn("Aufnahme nach Wake-Word fehlgeschlagen", err.getvalue())
        self.assertEqual(len(stt_calls), 1)  # nur der zweite Wake kam durch

    def test_feedback_policy_with_tts_off_logs_only(self):
        # tts aus → der Detection-Thread darf KEIN Qt-Fenster öffnen (Qt
        # lebt im Haupt-Thread) und spricht auch nicht: das Feedback
        # bleibt Journal-Zeile (owner 2027-01-01, voice.tts.enable).
        cfg = dataclasses.replace(self.cfg, busy_policy="feedback", tts_enable=False)
        stt_calls, _agent_calls = self._record_stages(["erst"])
        spoke: list = []
        daemon.tts.speak = lambda text, c: spoke.append(text)

        def fake_oww(cfg, on_detection):
            on_detection([b"pre-roll"])
            time.sleep(0.15)
            on_detection([b"pre-roll"])  # busy → Feedback nur als Journal-Zeile

        daemon.wakeword.run_openwakeword = fake_oww
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = daemon._run_wakeword_mode(cfg)

        self.assertEqual(rc, 1)
        self.assertEqual(len(stt_calls), 1)
        self.assertEqual(spoke, [])  # keine Sprachausgabe bei tts aus
        self.assertIn("tts aus", err.getvalue())


if __name__ == "__main__":
    unittest.main()