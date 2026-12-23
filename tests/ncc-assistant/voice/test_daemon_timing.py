"""Stage timings in daemon.run_turn.

The turn log must answer "was hat wie lange gedauert" — a qwen harness turn
ran ~5 min on 2026-12-23 with no way to see which stage ate the time. Every
stage (aufnahme/stt/confirm/agent/tts) plus gesamt lands in result.timings
and shows up in format(); the edges stay mocked (no mic, no network, no Qt).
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

from voice import daemon  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402


class RunTurnTimingTests(unittest.TestCase):
    def setUp(self):
        self.cfg = VoiceConfig.from_env({})
        self._saved = {
            "record": daemon.audio.record_until_silence,
            "transcribe": daemon.stt.transcribe,
            "confirm": daemon.confirm.confirm_transcript,
            "agent": daemon.agent_bridge.run_agent_turn,
            "speak": daemon._speak_quietly,
        }
        daemon.audio.record_until_silence = lambda cfg: b"RIFFfakewav"
        daemon.stt.transcribe = lambda wav, cfg: "öffne firefox"
        daemon.confirm.confirm_transcript = lambda t, c: (t, True)
        daemon.agent_bridge.run_agent_turn = lambda t, h: ("okay", "")
        daemon._speak_quietly = lambda *a, **k: None

    def tearDown(self):
        daemon.audio.record_until_silence = self._saved["record"]
        daemon.stt.transcribe = self._saved["transcribe"]
        daemon.confirm.confirm_transcript = self._saved["confirm"]
        daemon.agent_bridge.run_agent_turn = self._saved["agent"]
        daemon._speak_quietly = self._saved["speak"]

    def test_all_stages_timed(self):
        result = daemon.run_turn(self.cfg, with_agent=True)
        for stage in ("aufnahme", "stt", "confirm", "agent", "tts", "gesamt"):
            self.assertIn(stage, result.timings)
            self.assertGreaterEqual(result.timings[stage], 0.0)
        # gesamt spans the whole turn, so it covers the agent stage
        self.assertGreaterEqual(result.timings["gesamt"], result.timings["agent"])

    def test_transcribe_mode_times_two_stages(self):
        result = daemon.run_turn(self.cfg, with_agent=False)
        self.assertIn("aufnahme", result.timings)
        self.assertIn("stt", result.timings)
        self.assertIn("gesamt", result.timings)
        self.assertNotIn("agent", result.timings)

    def test_cancelled_turn_still_timed(self):
        daemon.confirm.confirm_transcript = lambda t, c: (t, False)
        result = daemon.run_turn(self.cfg, with_agent=True)
        self.assertIn("confirm", result.timings)
        self.assertIn("gesamt", result.timings)
        self.assertNotIn("agent", result.timings)

    def test_format_lists_zeiten(self):
        result = daemon.run_turn(self.cfg, with_agent=True)
        self.assertIn("Zeiten:", result.format())


if __name__ == "__main__":
    unittest.main()