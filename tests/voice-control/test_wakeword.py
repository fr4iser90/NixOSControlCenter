"""Unit tests for the openWakeWord detection loop (fakes only, no hardware).

The gate env is stdlib-only (plain ``python3 -m unittest``), so numpy,
sounddevice and openwakeword are injected as fakes via sys.modules and
restored afterwards. The fake Model mirrors the real openwakeword 0.6.0 API
surface used by wakeword.py — ``predict()`` and ``reset()``, nothing else —
so calling a nonexistent method (e.g. the old ``reset_buffers()`` that
crash-looped the host daemon on 2026-12-23) fails here exactly like on the
host. The fake stream hands out 2-D ``(frames, channels)`` data like
sounddevice does, witnessing the ``.flatten()`` contract before predict().
"""

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "nixos/modules/specialized/voice-control"
)
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

from voice import wakeword  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402

_FAKE_MODULES = ("numpy", "sounddevice", "openwakeword", "openwakeword.model")


class StreamDone(Exception):
    """Sentinel: the fake input stream is exhausted (breaks the loop)."""


class _FakeNdarray:
    """Keeps the 2-D structure; only ``.flatten()`` may hand it to predict()."""

    def __init__(self, data):
        self.data = data

    def flatten(self):
        flat = []
        for item in self.data:
            if isinstance(item, (list, tuple)):
                flat.extend(item)
            else:
                flat.append(item)
        return flat


class _FakeModel:
    """openwakeword 0.6.0 Model API: predict() + reset() — nothing else."""

    instances: list["_FakeModel"] = []
    score_script: list[dict] = []
    event_log: list | None = None

    def __init__(self, wakeword_models=None, inference_framework=None, **kwargs):
        self.wakeword_models = list(wakeword_models or [])
        self.inference_framework = inference_framework
        self.predicted: list = []
        self.reset_calls = 0
        _FakeModel.instances.append(self)

    def predict(self, frame, **kwargs):
        self.predicted.append(frame)
        idx = min(len(self.predicted) - 1, len(_FakeModel.score_script) - 1)
        return _FakeModel.score_script[idx]

    def reset(self):
        self.reset_calls += 1
        if _FakeModel.event_log is not None:
            _FakeModel.event_log.append("model.reset")


class _FakeInputStream:
    frames_to_serve = 4  # reads before StreamDone

    def __init__(self, *args, **kwargs):
        self.reads = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        self.reads += 1
        if self.reads > _FakeInputStream.frames_to_serve:
            raise StreamDone()
        # sounddevice liefert 2-D-Daten (frames, channels) — hier (n, 1).
        return (tuple((0,) for _ in range(n)), False)


def _make_cfg(model_file: Path, sensitivity: float = 0.5) -> VoiceConfig:
    return VoiceConfig(
        endpoint="http://localhost:11434/v1",
        api_key=None,
        api_header_name=None,
        language="de",
        stt_model="stt",
        stt_path="/audio/transcriptions",
        stt_timeout=30,
        tts_model="de_DE-kerstin-low",
        tts_voice="de_DE-kerstin-low",
        tts_path="/audio/speech",
        tts_response_format=None,
        tts_playback="pw-play",
        actions_file=None,
        wake_word_engine="openwakeword",
        wake_word_model="hey_jarvis",
        wake_word_model_file=str(model_file),
        wake_word_sensitivity=sensitivity,
    )


class WakeWordDetectionTest(unittest.TestCase):
    def setUp(self):
        _FakeModel.instances = []
        _FakeModel.score_script = [{"hey_jarvis": 0.01}]
        _FakeModel.event_log = None

        self._saved = {name: sys.modules.get(name) for name in _FAKE_MODULES}

        numpy_mod = types.ModuleType("numpy")
        numpy_mod.int16 = "int16"
        numpy_mod.asarray = lambda data, dtype=None: _FakeNdarray(data)

        sd_mod = types.ModuleType("sounddevice")
        sd_mod.InputStream = _FakeInputStream

        oww_mod = types.ModuleType("openwakeword")
        oww_model_mod = types.ModuleType("openwakeword.model")
        oww_model_mod.Model = _FakeModel
        oww_mod.model = oww_model_mod

        sys.modules["numpy"] = numpy_mod
        sys.modules["sounddevice"] = sd_mod
        sys.modules["openwakeword"] = oww_mod
        sys.modules["openwakeword.model"] = oww_model_mod

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.model_file = Path(self._tmp.name) / "hey_jarvis_v0.1.onnx"
        self.model_file.write_bytes(b"")  # _resolve_model prüft is_file()

    def tearDown(self):
        for name in _FAKE_MODULES:
            saved = self._saved[name]
            if saved is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved

    def test_detection_resets_model_then_fires_callback(self):
        # Regression witness (Host-Crash 2026-12-23): der Detection-Pfad rief
        # model.reset_buffers() auf — openwakeword 0.6.0 kennt nur Model.reset().
        # Der Fake spiegelt die echte API, ein Regressionsaufruf wirft hier
        # AttributeError wie im Daemon.
        _FakeModel.score_script = [
            {"hey_jarvis": 0.01},
            {"hey_jarvis": 0.02},
            {"hey_jarvis": 0.90},  # Trigger
            {"hey_jarvis": 0.01},
        ]
        events: list = []
        _FakeModel.event_log = events
        cfg = _make_cfg(self.model_file, sensitivity=0.5)

        with self.assertRaises(StreamDone):
            wakeword.run_openwakeword(cfg, lambda: events.append("detect"))

        self.assertEqual(events, ["model.reset", "detect"])
        model = _FakeModel.instances[-1]
        self.assertEqual(model.reset_calls, 1)
        self.assertEqual(model.inference_framework, "onnx")
        self.assertEqual(len(model.predicted), 4)
        # Flatten-Vertrag: predict() bekommt flache 1-D-Frames (kein 2-D-Array).
        for frame in model.predicted:
            self.assertIsInstance(frame, list)
            self.assertEqual(len(frame), wakeword.FRAME_SAMPLES)
            self.assertTrue(all(isinstance(sample, int) for sample in frame))

    def test_below_sensitivity_never_fires(self):
        _FakeModel.score_script = [{"hey_jarvis": 0.49}]
        events: list = []
        cfg = _make_cfg(self.model_file, sensitivity=0.5)

        with self.assertRaises(StreamDone):
            wakeword.run_openwakeword(cfg, lambda: events.append("detect"))

        self.assertEqual(events, [])
        self.assertEqual(_FakeModel.instances[-1].reset_calls, 0)

    def test_missing_model_file_raises_unavailable(self):
        cfg = _make_cfg(Path(self._tmp.name) / "gibt-es-nicht.onnx")
        with self.assertRaises(wakeword.WakeWordUnavailable):
            wakeword.run_openwakeword(cfg, lambda: None)


if __name__ == "__main__":
    unittest.main()