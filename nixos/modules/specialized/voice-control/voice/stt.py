"""STT client for the OpenAI-compatible gateway (``/v1/audio/transcriptions``).

Pure builders are stdlib-only and unit-tested; the network call uses urllib so
the runtime needs no third-party HTTP dependency.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid

from .config import VoiceConfig


class SttError(RuntimeError):
    """Transcription failed (network, HTTP status, or unparsable answer)."""


def build_multipart(
    boundary: str,
    fields: dict[str, str],
    filename: str,
    file_bytes: bytes,
    file_field: str = "file",
    file_mime: str = "audio/wav",
) -> bytes:
    """RFC 2388-style multipart body for the transcriptions request."""
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {file_mime}\r\n\r\n".encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts)


def parse_transcript_response(content_type: str, body: bytes) -> str:
    """Accept JSON ``{"text": …}`` (OpenAI) or a plain-text answer."""
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        raise SttError("STT leer")
    if "json" in (content_type or "").lower() or text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SttError(f"STT Antwort kein gültiges JSON: {exc}") from exc
        if isinstance(data, dict):
            for key in ("text", "transcript", "result"):
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            raise SttError(f"STT JSON ohne Text-Feld: {sorted(data)[:5]}")
    return text


def build_request(
    cfg: VoiceConfig, wav_bytes: bytes, boundary: str | None = None
) -> urllib.request.Request:
    """Request object for one transcription (no network yet)."""
    boundary = boundary or f"nccvoice{uuid.uuid4().hex}"
    fields = {"model": cfg.stt_model, "response_format": "json"}
    if cfg.language:
        fields["language"] = cfg.language
    body = build_multipart(boundary, fields, "voice.wav", wav_bytes)
    request = urllib.request.Request(cfg.stt_url, data=body, method="POST")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    for name, value in cfg.auth_headers().items():
        request.add_header(name, value)
    return request


def transcribe(wav_bytes: bytes, cfg: VoiceConfig) -> str:
    """Recorded WAV bytes → transcript text. Raises SttError on any failure."""
    if not wav_bytes:
        raise SttError("leere Audio-Aufnahme")
    request = build_request(cfg, wav_bytes)
    try:
        with urllib.request.urlopen(request, timeout=cfg.stt_timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        raise SttError(f"STT HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise SttError(f"STT nicht erreichbar ({cfg.stt_url}): {exc}") from exc
    return parse_transcript_response(content_type, body)