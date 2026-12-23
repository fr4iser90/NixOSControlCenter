"""Tests for the voice confirmation popup logic + its run_turn integration.

The Qt dialog itself needs a display (smoke-tested live on the host), so these
tests cover the stdlib-only contract around it: the disabled passthrough, the
fail-open fallback (no display → send, never block the flow), and that run_turn
inserts the confirm step — an edited transcript reaches the agent, a cancel
discards the turn, and transcribe-only mode never shows the popup.

``_qt_confirm`` and the daemon's audio/STT/agent/speak edges are mocked: no
PySide6, no display, no microphone, no network in the gate.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "nixos/modules/specialized/ncc-assistant"
)
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

from voice import confirm, daemon  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402


def _cfg(enabled: bool = True) -> VoiceConfig:
    env = {} if enabled else {"NCC_VOICE_CONFIRM_ENABLE": "false"}
    return VoiceConfig.from_env(env)


class ConfirmTranscriptTests(unittest.TestCase):
    def setUp(self):
        self._orig_qt = confirm._qt_confirm

    def tearDown(self):
        confirm._qt_confirm = self._orig_qt

    def test_disabled_passthrough(self):
        # confirm off → original transcript, ok=True, and Qt is never touched
        called: list = []
        confirm._qt_confirm = lambda t, c: (called.append(t), (t, True))[1]
        text, ok = confirm.confirm_transcript("hallo", _cfg(enabled=False))
        self.assertEqual((text, ok), ("hallo", True))
        self.assertEqual(called, [])

    def test_fail_open_on_qt_error(self):
        # no display → _qt_confirm raises → fail-open sends the ORIGINAL text
        def _boom(t, c):
            raise RuntimeError("could not connect to display")

        confirm._qt_confirm = _boom
        text, ok = confirm.confirm_transcript("Christotersdien", _cfg())
        self.assertEqual((text, ok), ("Christotersdien", True))

    def test_delegates_when_enabled(self):
        confirm._qt_confirm = lambda t, c: ("korrigiert", True)
        text, ok = confirm.confirm_transcript("Christotersdien", _cfg())
        self.assertEqual((text, ok), ("korrigiert", True))

    def test_cancel_propagates(self):
        confirm._qt_confirm = lambda t, c: ("", False)
        text, ok = confirm.confirm_transcript("x", _cfg())
        self.assertEqual((text, ok), ("", False))


class RunTurnConfirmTests(unittest.TestCase):
    def setUp(self):
        self.cfg = VoiceConfig.from_env({})
        self.agent_calls: list = []
        # stub every edge run_turn touches: no mic, no network, no Qt, no TTS
        self._saved = {
            "record": daemon.audio.record_until_silence,
            "transcribe": daemon.stt.transcribe,
            "confirm": daemon.confirm.confirm_transcript,
            "agent": daemon.agent_bridge.run_agent_turn,
            "speak": daemon._speak_quietly,
        }
        daemon.audio.record_until_silence = lambda cfg: b"RIFFfakewav"
        daemon.stt.transcribe = lambda wav, cfg: "Christotersdien"
        daemon.agent_bridge.run_agent_turn = lambda t, h: (
            self.agent_calls.append(t),
            ("antwort", ""),
        )[1]
        daemon._speak_quietly = lambda *a, **k: None

    def tearDown(self):
        daemon.audio.record_until_silence = self._saved["record"]
        daemon.stt.transcribe = self._saved["transcribe"]
        daemon.confirm.confirm_transcript = self._saved["confirm"]
        daemon.agent_bridge.run_agent_turn = self._saved["agent"]
        daemon._speak_quietly = self._saved["speak"]

    def test_confirmed_transcript_reaches_agent(self):
        daemon.confirm.confirm_transcript = lambda t, c: (t, True)
        result = daemon.run_turn(self.cfg, with_agent=True)
        self.assertEqual(self.agent_calls, ["Christotersdien"])
        self.assertEqual(result.reply, "antwort")
        self.assertEqual(result.transcript, "Christotersdien")

    def test_edited_transcript_reaches_agent(self):
        # the popup returned the user's edit → the agent must get the EDIT
        daemon.confirm.confirm_transcript = lambda t, c: ("Terminal sleep 20", True)
        result = daemon.run_turn(self.cfg, with_agent=True)
        self.assertEqual(self.agent_calls, ["Terminal sleep 20"])
        self.assertEqual(result.transcript, "Terminal sleep 20")

    def test_cancel_discards_turn(self):
        # user cancelled → no agent call, no reply, no error (TTS not reached)
        daemon.confirm.confirm_transcript = lambda t, c: (t, False)
        result = daemon.run_turn(self.cfg, with_agent=True)
        self.assertEqual(self.agent_calls, [])
        self.assertEqual(result.reply, "")
        self.assertEqual(result.error, "")

    def test_transcribe_mode_skips_confirm(self):
        # with_agent=False (transcribe only) → the popup must never run
        def _boom(t, c):
            raise AssertionError("confirm must not run in transcribe mode")

        daemon.confirm.confirm_transcript = _boom
        result = daemon.run_turn(self.cfg, with_agent=False)
        self.assertEqual(result.transcript, "Christotersdien")
        self.assertEqual(self.agent_calls, [])


if __name__ == "__main__":
    unittest.main()