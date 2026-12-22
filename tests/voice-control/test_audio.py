"""Unit tests for voice-control audio frame geometry (pure, no hardware)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "nixos/modules/specialized/voice-control"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice import audio  # noqa: E402

# webrtcvad accepts only 10/20/30 ms frames at 16 kHz:
# 160/320/480 samples = 320/640/960 bytes as int16 mono.
VALID_FRAME_SAMPLES_16K = (160, 320, 480)


class FrameGeometryTest(unittest.TestCase):
    def test_frame_is_30ms_at_16khz(self):
        self.assertEqual(audio.SAMPLE_RATE, 16000)
        self.assertEqual(audio._FRAME_MS, 30)
        self.assertEqual(audio._FRAME_SAMPLES, 480)

    def test_frame_formula_uses_ms_over_1000(self):
        # Regression witness: `// 100` instead of `// 1000` yielded 4800-sample
        # (300 ms) frames; webrtcvad rejects those with "Error while processing
        # frame", breaking every `ncc voice listen`/`transcribe` turn.
        self.assertEqual(
            audio._FRAME_SAMPLES,
            audio.SAMPLE_RATE * audio._FRAME_MS // 1000,
        )

    def test_frame_bytes_are_webrtcvad_valid(self):
        frame_bytes = audio._FRAME_SAMPLES * 2  # int16 mono
        self.assertIn(frame_bytes, (s * 2 for s in VALID_FRAME_SAMPLES_16K))

    def test_webrtcvad_accepts_frame_when_installed(self):
        try:
            import webrtcvad
        except ImportError:
            self.skipTest("webrtcvad nicht installiert (Gates-Env)")
        self.assertTrue(
            webrtcvad.valid_rate_and_frame_length(
                audio.SAMPLE_RATE, audio._FRAME_SAMPLES
            )
        )


if __name__ == "__main__":
    unittest.main()