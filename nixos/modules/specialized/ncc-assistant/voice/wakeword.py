"""Trigger engines: push-to-talk (Unix socket) and openWakeWord (always-on).

The PTT engine is stdlib-only: the daemon listens on a Unix socket and
``ncc voice listen`` (or any compositor hotkey bound to the CLI) sends one
command line, receiving the result back.

The openWakeWord engine streams the microphone through the ONNX model. Models
are NOT part of the Nix build (upstream ships none): use ``wakeWord.modelFile``
for a self-trained/downloaded model, or let the first run download the
pretrained ``hey_jarvis`` ONNX model into the user cache.
"""

from __future__ import annotations

import os
import socket
import tempfile
from collections import deque
from pathlib import Path

from .config import VoiceConfig

MODEL_CACHE_DIRNAME = "ncc-voice"
FRAME_SAMPLES = 1280  # openWakeWord expects 80 ms @ 16 kHz
# Pre-roll ring: the detection loop keeps the last ~1.5 s of mic audio so the
# callback can prepend what was said right before/around the wake word.
PREROLL_SECONDS = 1.5


class WakeWordUnavailable(RuntimeError):
    """The openWakeWord engine cannot run (missing package or model)."""


# --------------------------------------------------------------------------
# PTT engine (Unix socket)
# --------------------------------------------------------------------------


def serve(socket_path: str, handle) -> None:
    """Listen for one command per connection; ``handle(cmd) -> str`` result."""
    path = Path(socket_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(socket_path)
    server.listen(4)
    try:
        while True:
            conn, _ = server.accept()
            try:
                with conn:
                    data = conn.recv(4096)
                    if not data:
                        continue
                    command = data.decode("utf-8", errors="replace").strip()
                    if command == "quit":
                        return
                    try:
                        reply = handle(command)
                    except Exception as exc:  # noqa: BLE001 — daemon keeps serving
                        reply = f"FEHLER: {exc}"
                    conn.sendall((reply + "\n").encode("utf-8"))
            except (OSError, BrokenPipeError):
                continue
    finally:
        server.close()
        path.unlink(missing_ok=True)


def trigger(socket_path: str, payload: str, timeout: float = 60.0) -> str:
    """Client side: send one command, return the daemon's reply line."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(socket_path)
        conn.sendall((payload + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks).decode("utf-8", errors="replace").strip()


# --------------------------------------------------------------------------
# openWakeWord engine
# --------------------------------------------------------------------------


def _model_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / MODEL_CACHE_DIRNAME / "models"


def _resolve_model(cfg: VoiceConfig):
    """Explicit modelFile first, then a cached pretrained model.

    Returns (model_path, download_name_or_None). Raises WakeWordUnavailable
    with an actionable message when neither exists and downloading is not
    possible (offline / no package).
    """
    if cfg.wake_word_model_file:
        path = Path(cfg.wake_word_model_file).expanduser()
        if not path.is_file():
            raise WakeWordUnavailable(
                f"wakeWord.modelFile zeigt ins Leere: {path}"
            )
        return str(path), None

    cache = _model_cache_dir()
    if cache.is_dir():
        matches = sorted(cache.glob(f"{cfg.wake_word_model}*.onnx"))
        if matches:
            return str(matches[-1]), None

    # First run: download the pretrained model set into the user cache.
    try:
        from openwakeword.utils import download_models
    except ImportError as exc:
        raise WakeWordUnavailable(
            "openwakeword-Paket nicht verfügbar — wakeWord.engine='ptt' nutzen "
            "oder das Modul mit openwakeword-Engine neu bauen"
        ) from exc
    try:
        download_models([cfg.wake_word_model], str(cache))
    except Exception as exc:  # noqa: BLE001 — network errors are expected here
        raise WakeWordUnavailable(
            f"Modell '{cfg.wake_word_model}' nicht im Cache und Download fehlgeschlagen "
            f"({exc}) — wakeWord.modelFile setzen (eigenes trainiertes .onnx-Modell)"
        ) from exc
    matches = sorted(cache.glob(f"{cfg.wake_word_model}*.onnx"))
    if not matches:
        raise WakeWordUnavailable(
            f"kein .onnx-Modell '{cfg.wake_word_model}*' im Cache nach Download"
        )
    return str(matches[-1]), None


def run_openwakeword(cfg: VoiceConfig, on_detection) -> None:
    """Block forever: stream mic → model → ``on_detection(preroll)`` on trigger.

    ``on_detection`` receives the pre-roll snapshot: the last ~PREROLL_SECONDS
    of mic audio as PCM16 frames (``bytes``, 16 kHz mono, trigger frame
    included). Motivation (measured 2026-12-23): detection fires mid/after
    "Hey Jarvis", and a capture that starts at the first voice-like frame cut
    the utterance beginning — a 0.9 s capture made the STT hallucinate
    "Vielen Dank." out of near-silence.
    """
    import numpy as np
    import sounddevice as sd

    try:
        from openwakeword.model import Model
    except ImportError as exc:
        raise WakeWordUnavailable(
            "openwakeword-Paket nicht importierbar — wakeWord.engine='ptt' nutzen"
        ) from exc

    model_path, _ = _resolve_model(cfg)
    model = Model(wakeword_models=[model_path], inference_framework="onnx")

    frame_ms = FRAME_SAMPLES * 1000 // 16000  # 80 ms @ 16 kHz
    ring: deque[bytes] = deque(
        maxlen=max(1, int(PREROLL_SECONDS * 1000 // frame_ms))
    )

    with sd.InputStream(
        samplerate=16000, channels=1, dtype="int16", blocksize=FRAME_SAMPLES
    ) as stream:
        while True:
            data, _overflowed = stream.read(FRAME_SAMPLES)
            arr = np.asarray(data, dtype=np.int16)
            # Ring VOR predict füllen: der Snapshot beim Trigger enthält dann
            # auch den Trigger-Frame selbst. (tobytes() auf dem 2-D-Array ist
            # dasselbe PCM16-Byte-Bild wie die flache Ansicht.)
            ring.append(arr.tobytes())
            # sounddevice liefert (frames, channels) — Model.predict() erwartet
            # flache 16-kHz-Samples, sonst crasht onnxruntime mit Invalid input shape.
            scores = model.predict(arr.flatten())
            if scores and max(scores.values()) >= cfg.wake_word_sensitivity:
                # Predictions- + Feature-Puffer leeren (openwakeword 0.6.0:
                # Model.reset()) — sonst kann derselbe Trigger-Laut während
                # der laufenden Pipeline erneut ausschlagen.
                model.reset()
                on_detection(list(ring))