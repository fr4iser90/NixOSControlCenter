"""Microphone capture with VAD-based end detection → WAV bytes.

Third-party imports (sounddevice, webrtcvad, numpy) happen inside the function
so the rest of the package stays importable without audio hardware or deps.
"""

from __future__ import annotations

import io
import wave

from .config import VoiceConfig

SAMPLE_RATE = 16000
# webrtcvad frame sizes (samples at 16 kHz): 10/20/30 ms
_FRAME_MS = 30
_FRAME_SAMPLES = SAMPLE_RATE * _FRAME_MS // 1000  # 480 samples = 30 ms @ 16 kHz


def record_until_silence(
    cfg: VoiceConfig,
    pre_roll: list[bytes] | None = None,
    stop_event=None,
) -> bytes:
    """Record from the default input until speech stops; return WAV bytes.

    Starts collecting on the first voice-like frame, stops after
    ``vad_silence_ms`` of silence, hard-caps at ``vad_max_seconds``.

    ``stop_event`` (any object with ``.is_set()``) aborts at the next frame
    boundary — the confirm popup's mic dictation uses it so closing the
    dialog stops the recording instead of leaving the mic open.

    ``pre_roll`` (PCM16 frames captured by the wake-word loop right before/
    around the trigger) is prepended and counts as speech: detection fires
    mid/after the wake word, so without it the utterance beginning was cut —
    a 0.9 s capture made the STT hallucinate "Vielen Dank." (measured
    2026-12-23). A wake-word-only utterance then yields honest audio (the
    wake word itself) instead of near-silence, and the confirmation popup
    stays the human gate. Frame sizes may mix (wake loop: 80 ms, VAD: 30 ms)
    — the WAV is raw PCM16 mono either way, so the cap counts bytes.
    """
    import numpy as np
    import sounddevice as sd
    import webrtcvad

    vad = webrtcvad.Vad(cfg.vad_aggressiveness)
    frame_bytes = _FRAME_SAMPLES * 2  # int16 mono
    silence_frames_needed = max(1, cfg.vad_silence_ms // _FRAME_MS)
    max_bytes = cfg.vad_max_seconds * SAMPLE_RATE * 2

    collected: list[bytes] = list(pre_roll or [])
    collected_bytes = sum(len(f) for f in collected)
    # Pre-roll (the wake word itself) counts as speech from the start —
    # otherwise a wake-only utterance would never "start" and block until
    # the max-seconds cap.
    started = bool(collected)
    silent_run = 0

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=_FRAME_SAMPLES,
    ) as stream:
        while collected_bytes < max_bytes:
            if stop_event is not None and stop_event.is_set():
                break
            data, _overflowed = stream.read(_FRAME_SAMPLES)
            frame = np.asarray(data, dtype=np.int16).tobytes()[:frame_bytes]
            if len(frame) < frame_bytes:
                break
            is_speech = vad.is_speech(frame, SAMPLE_RATE)
            if is_speech:
                started = True
                silent_run = 0
            elif started:
                silent_run += 1
                if silent_run >= silence_frames_needed:
                    break
            if started:
                collected.append(frame)
                collected_bytes += len(frame)

    if not started or not collected:
        raise RuntimeError("Keine Sprache erkannt (Timeout)")

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(b"".join(collected))
    return buffer.getvalue()