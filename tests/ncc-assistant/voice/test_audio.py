"""Unit tests for voice audio capture: frame geometry + pre-roll (fakes only).

numpy/sounddevice/webrtcvad are injected as fakes via sys.modules (the gate
env is stdlib-only). The fakes witness the real contracts: 30-ms VAD frames,
``np.asarray(...).tobytes()`` PCM16 capture, and the pre-roll semantics —
wake-loop frames count as speech so a wake-word-only utterance yields honest
audio instead of a near-silence capture (the "Vielen Dank." hallucination,
measured 2026-12-23).
"""

from __future__ import annotations

import dataclasses
import io
import struct
import sys
import threading
import types
import unittest
import wave
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "nixos/modules/specialized/ncc-assistant"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice import audio  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402

# webrtcvad accepts only 10/20/30 ms frames at 16 kHz:
# 160/320/480 samples = 320/640/960 bytes as int16 mono.
VALID_FRAME_SAMPLES_16K = (160, 320, 480)

_FAKE_MODULES = ("numpy", "sounddevice", "webrtcvad")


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


# --------------------------------------------------------------------------
# record_until_silence — pre-roll capture (fakes)
# --------------------------------------------------------------------------


def _frame(fill: int, samples: int = audio._FRAME_SAMPLES) -> bytes:
    """A distinguishable PCM16 frame (all samples == fill)."""
    return struct.pack("<%dh" % samples, *([fill] * samples))


def _wav_data(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
        return wav.readframes(wav.getnframes())


class _FakeVad:
    script: list = []

    def __init__(self, aggressiveness):
        self.aggressiveness = aggressiveness

    def is_speech(self, frame, rate):
        return _FakeVad.script.pop(0) if _FakeVad.script else False


class _FakeStream:
    """Hands out scripted frames; exhausted → short read (stream end).

    ``endless`` serves uniform ``fill`` frames forever (cap tests).
    """

    frames: list = []
    endless = False
    fill = 0

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        if self.frames:
            return (self.frames.pop(0), False)
        if _FakeStream.endless:
            return (_frame(_FakeStream.fill), False)
        return (b"", False)


class _FakeNdarray:
    def __init__(self, data):
        self._data = data

    def tobytes(self):
        return self._data


class RecordUntilSilenceTests(unittest.TestCase):
    def setUp(self):
        _FakeVad.script = []
        _FakeStream.frames = []
        _FakeStream.endless = False
        _FakeStream.fill = 0

        self._saved = {name: sys.modules.get(name) for name in _FAKE_MODULES}

        numpy_mod = types.ModuleType("numpy")
        numpy_mod.int16 = "int16"
        numpy_mod.asarray = lambda data, dtype=None: _FakeNdarray(data)

        sd_mod = types.ModuleType("sounddevice")
        sd_mod.InputStream = _FakeStream

        vad_mod = types.ModuleType("webrtcvad")
        vad_mod.Vad = _FakeVad

        sys.modules["numpy"] = numpy_mod
        sys.modules["sounddevice"] = sd_mod
        sys.modules["webrtcvad"] = vad_mod

        self.cfg = VoiceConfig.from_env({})
        # vad_silence_ms default 800 → 26 silence frames end the recording;
        # the 26th breaks BEFORE being collected (25 land in the WAV).
        self.silence_frames = self.cfg.vad_silence_ms // audio._FRAME_MS

    def tearDown(self):
        for name in _FAKE_MODULES:
            saved = self._saved[name]
            if saved is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved

    def test_pre_roll_counts_as_speech_and_is_prepended(self):
        # Wake-only utterance (nothing said after "Hey Jarvis"): the pre-roll
        # counts as speech, so the capture is honest audio (the wake word
        # itself) instead of blocking to the cap or raising "Keine Sprache" —
        # STT then hears "Hey Jarvis" and the confirm popup is the human gate.
        pre = [_frame(1), _frame(2)]
        _FakeStream.frames = [_frame(0)] * self.silence_frames
        wav = audio.record_until_silence(self.cfg, pre_roll=pre)
        self.assertEqual(
            _wav_data(wav),
            b"".join(pre) + _frame(0) * (self.silence_frames - 1),
        )

    def test_without_preroll_silence_raises(self):
        # Old contract unchanged: no pre-roll + no speech → RuntimeError.
        _FakeStream.frames = [_frame(0)] * 5
        with self.assertRaises(RuntimeError):
            audio.record_until_silence(self.cfg)

    def test_preroll_then_speech_then_silence(self):
        pre = [_frame(9)]
        _FakeVad.script = [True, True]  # two voice frames, then silence
        _FakeStream.frames = (
            [_frame(3), _frame(4)] + [_frame(0)] * self.silence_frames
        )
        wav = audio.record_until_silence(self.cfg, pre_roll=pre)
        self.assertEqual(
            _wav_data(wav),
            _frame(9) + _frame(3) + _frame(4) + _frame(0) * (self.silence_frames - 1),
        )

    def test_max_seconds_cap_counts_bytes_not_frames(self):
        # Pre-roll frames are 80 ms (wake loop), VAD frames 30 ms — the cap
        # counts BYTES so mixed frame sizes cannot overshoot vad_max_seconds.
        cfg = dataclasses.replace(self.cfg, vad_max_seconds=1)  # 32000 bytes
        pre = [_frame(7)]
        _FakeStream.endless = True
        _FakeStream.fill = 5
        _FakeVad.script = [True] * 100
        wav = audio.record_until_silence(cfg, pre_roll=pre)
        data = _wav_data(wav)
        frame_bytes = audio._FRAME_SAMPLES * 2
        self.assertLessEqual(len(data), 1 * audio.SAMPLE_RATE * 2 + frame_bytes)
        self.assertTrue(data.startswith(_frame(7)))
        # It really recorded up to the cap (not just the pre-roll).
        self.assertGreater(len(data), audio.SAMPLE_RATE)

    def test_stop_event_aborts_without_preroll(self):
        # Diktat-Stopp (Popup-Dialog zu → stop_event): die Aufnahme bricht
        # an der nächsten Frame-Grenze ab, BEVOR Frames gelesen werden —
        # ohne Pre-roll gibt es dann nichts → RuntimeError (Worker verwirft).
        stop = threading.Event()
        stop.set()
        _FakeStream.frames = [_frame(3)] * 50
        with self.assertRaises(RuntimeError):
            audio.record_until_silence(self.cfg, stop_event=stop)
        self.assertEqual(len(_FakeStream.frames), 50)  # keiner gelesen

    def test_stop_event_with_preroll_returns_preroll(self):
        # Mit Pre-roll startet die Aufnahme sofort → Stopp liefert das
        # ehrliche Pre-Roll-Audio zurück, ohne einen Live-Frame zu lesen.
        stop = threading.Event()
        stop.set()
        pre = [_frame(1), _frame(2)]
        _FakeStream.frames = [_frame(3)] * 50
        wav = audio.record_until_silence(self.cfg, pre_roll=pre, stop_event=stop)
        self.assertEqual(_wav_data(wav), b"".join(pre))
        self.assertEqual(len(_FakeStream.frames), 50)


if __name__ == "__main__":
    unittest.main()