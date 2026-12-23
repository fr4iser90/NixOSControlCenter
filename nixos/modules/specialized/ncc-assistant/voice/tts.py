"""TTS client for the OpenAI-compatible gateway (``/v1/audio/speech``) + playback.

Request building is pure and unit-tested; playback shells out to the configured
player (pw-play by default) with an argv list — no shell.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from .config import VoiceConfig


class TtsError(RuntimeError):
    """Synthesis or playback failed."""


def build_payload(cfg: VoiceConfig, text: str) -> dict:
    payload = {"model": cfg.tts_model, "input": text, "voice": cfg.tts_voice}
    if cfg.tts_response_format:
        payload["response_format"] = cfg.tts_response_format
    return payload


def build_request(cfg: VoiceConfig, text: str) -> urllib.request.Request:
    body = json.dumps(build_payload(cfg, text), ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(cfg.tts_url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "audio/wav")
    for name, value in cfg.auth_headers().items():
        request.add_header(name, value)
    return request


def synthesize(text: str, cfg: VoiceConfig) -> bytes:
    """Text → audio bytes. Raises TtsError on any failure."""
    text = (text or "").strip()
    if not text:
        raise TtsError("leerer Text")
    request = build_request(cfg, text)
    try:
        with urllib.request.urlopen(request, timeout=cfg.stt_timeout) as response:
            audio = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        raise TtsError(f"TTS HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise TtsError(f"TTS nicht erreichbar ({cfg.tts_url}): {exc}") from exc
    if not audio:
        raise TtsError("TTS lieferte leere Audiodaten")
    return audio


def play(audio: bytes, cfg: VoiceConfig) -> None:
    """Write audio to a temp file and play it with the configured player."""
    player = cfg.bins.get("pw_play") or cfg.tts_playback
    resolved = shutil.which(player)
    if not resolved:
        raise TtsError(f"Abspieler '{player}' nicht gefunden")
    suffix = ".pcm" if (cfg.tts_response_format or "") == "pcm" else ".wav"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
        handle.write(audio)
        path = handle.name
    try:
        # pw-play runs in real time: cap proportionally to the audio length
        # (gateway voices are 16 kHz mono 16-bit ≈ 32000 bytes/s) with margin.
        # A fixed 120 s killed a verbose reply mid-sentence (measured
        # 2026-12-23: tts stage 145.7 s → "timed out after 120 seconds").
        est_seconds = len(audio) / 32000.0
        result = subprocess.run(
            [resolved, path],
            check=False,
            timeout=max(120, int(est_seconds) + 60),
            capture_output=True,
        )
        if result.returncode != 0:
            detail = (result.stderr or b"").decode("utf-8", errors="replace")[:200]
            raise TtsError(f"Abspiel fehlgeschlagen ({result.returncode}): {detail}")
    finally:
        Path(path).unlink(missing_ok=True)


def speak(text: str, cfg: VoiceConfig) -> None:
    """synthesize + play in one step."""
    play(synthesize(text, cfg), cfg)