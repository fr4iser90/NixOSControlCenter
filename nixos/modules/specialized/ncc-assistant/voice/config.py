"""Runtime configuration for the voice daemon/CLI — resolved from environment.

The NCC wrappers inject ``NCC_VOICE_*`` variables (mic/VAD/wake-word, STT/TTS,
agent harness). Voice is a feature of ncc-assistant: gateway endpoint/key fall
back to the assistant's own ``NCC_ASSISTANT_*`` values (same wrapper bakes
both), so one gateway setup covers chat, agent and voice.

Key resolution mirrors ncc-assistant ``core/store/config.py``:

    NCC_VOICE_API_KEY → NCC_ASSISTANT_API_KEY → OPENAI_API_KEY
    → key file (NCC_VOICE_API_KEY_FILE → NCC_ASSISTANT_API_KEY_FILE)

Stdlib only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

# OpenWakeWord detection threshold default; option voice.wakeWord.sensitivity.
DEFAULT_SENSITIVITY = 0.5

# The one binary the voice front-end itself needs (TTS playback). Everything
# else is the agent harness's domain. The Nix wrapper bakes an absolute store
# path (user units have a minimal PATH — no relying on lookup).
DEFAULT_BIN_DIRS = {
    "pw_play": "pw-play",
}


def normalize_endpoint(url: str) -> str:
    """Ensure the OpenAI-compatible base ends with /v1 when only a host was given.

    Mirrors ncc-assistant ``core/store/config.py::normalize_endpoint``.
    """
    u = url.strip().rstrip("/")
    parsed = urlparse(u)
    if parsed.path in ("", "/"):
        return f"{u}/v1"
    return u


def mask_key(key: str | None) -> str:
    """Short masked form for status output — never print the full key."""
    if not key:
        return "(kein Key gesetzt)"
    if len(key) <= 12:
        return "…"
    return f"{key[:6]}…{key[-4:]}"


def _read_key_file(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        value = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def _first_env(environ: dict[str, str], *names: str) -> str | None:
    for name in names:
        raw = environ.get(name)
        if raw is not None and raw.strip():
            return raw.strip()
    return None


def _load_api_key(environ: dict[str, str]) -> str | None:
    key = _first_env(
        environ, "NCC_VOICE_API_KEY", "NCC_ASSISTANT_API_KEY", "OPENAI_API_KEY"
    )
    if key:
        return key
    key_file = _first_env(
        environ, "NCC_VOICE_API_KEY_FILE", "NCC_ASSISTANT_API_KEY_FILE"
    )
    return _read_key_file(key_file)


@dataclass(frozen=True)
class VoiceConfig:
    endpoint: str
    api_key: str | None
    api_header_name: str | None
    language: str
    stt_model: str
    stt_path: str
    stt_timeout: int
    tts_model: str
    tts_voice: str
    tts_path: str
    tts_response_format: str | None
    tts_playback: str
    #: Speak the reply via TTS (default). False = the reply arrives as a
    #: notification window instead (voice.tts.enable, owner 2027-01-01).
    tts_enable: bool = True
    wake_word_engine: str = "ptt"
    wake_word_model: str = "hey_jarvis"
    wake_word_model_file: str | None = None
    wake_word_sensitivity: float = DEFAULT_SENSITIVITY
    vad_aggressiveness: int = 2
    vad_silence_ms: int = 800
    vad_max_seconds: int = 15
    #: Confirmation popup — the transcript is shown editable before the agent
    #: sees it, so an STT mishearing can be corrected instead of run verbatim.
    confirm_enabled: bool = True
    confirm_timeout: int = 5
    confirm_on_timeout: str = "send"  # send | cancel
    #: What a wake word does while a turn is running: queue (default — capture
    #: the command at detection time and process it FIFO after the current
    #: turn), feedback (say "busy", drop the command), drop (log only).
    busy_policy: str = "queue"
    socket_path: str = ""
    #: Agent harness for voice turns (native/qwen/dsh); None = assistant default.
    agent_harness: str | None = None
    bins: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_BIN_DIRS))

    @property
    def stt_url(self) -> str:
        return f"{self.endpoint}{self.stt_path}"

    @property
    def tts_url(self) -> str:
        return f"{self.endpoint}{self.tts_path}"

    def auth_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.api_key:
            if self.api_header_name:
                headers[self.api_header_name] = self.api_key
            else:
                headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "VoiceConfig":
        env = environ if environ is not None else dict(os.environ)

        endpoint_raw = (
            _first_env(env, "NCC_VOICE_ENDPOINT", "NCC_ASSISTANT_ENDPOINT")
            or "http://localhost:11434/v1"
        )
        endpoint = normalize_endpoint(endpoint_raw)

        language = _first_env(env, "NCC_VOICE_LANGUAGE") or "de"
        stt_model = _first_env(env, "NCC_VOICE_STT_MODEL") or "stt"
        stt_path = _first_env(env, "NCC_VOICE_STT_PATH") or "/audio/transcriptions"
        stt_timeout = int(_first_env(env, "NCC_VOICE_STT_TIMEOUT") or "30")
        tts_model = _first_env(env, "NCC_VOICE_TTS_MODEL") or "tts"
        tts_voice = _first_env(env, "NCC_VOICE_TTS_VOICE") or "de_DE-kerstin-low"
        tts_path = _first_env(env, "NCC_VOICE_TTS_PATH") or "/audio/speech"
        tts_response_format = _first_env(env, "NCC_VOICE_TTS_RESPONSE_FORMAT")
        tts_playback = _first_env(env, "NCC_VOICE_TTS_PLAYBACK") or "pw-play"
        tts_enable = (
            _first_env(env, "NCC_VOICE_TTS_ENABLE") or "true"
        ).strip().lower() not in ("false", "0", "no")

        engine = (_first_env(env, "NCC_VOICE_WAKEWORD_ENGINE") or "ptt").lower()
        if engine not in ("ptt", "openwakeword"):
            raise ValueError(
                f"NCC_VOICE_WAKEWORD_ENGINE: {engine!r} — erlaubt: ptt, openwakeword"
            )
        sensitivity = float(
            _first_env(env, "NCC_VOICE_WAKEWORD_SENSITIVITY") or str(DEFAULT_SENSITIVITY)
        )

        bins = {}
        for name, default in DEFAULT_BIN_DIRS.items():
            env_key = f"NCC_VOICE_BIN_{name.upper()}"
            bins[name] = _first_env(env, env_key) or default

        socket_path = _first_env(env, "NCC_VOICE_SOCKET") or _default_socket_path()

        confirm_enabled = (
            _first_env(env, "NCC_VOICE_CONFIRM_ENABLE") or "true"
        ).strip().lower() not in ("false", "0", "no")
        confirm_timeout = int(_first_env(env, "NCC_VOICE_CONFIRM_TIMEOUT_SECONDS") or "5")
        confirm_on_timeout = (
            _first_env(env, "NCC_VOICE_CONFIRM_ON_TIMEOUT") or "send"
        ).strip().lower()
        if confirm_on_timeout not in ("send", "cancel"):
            raise ValueError(
                f"NCC_VOICE_CONFIRM_ON_TIMEOUT: {confirm_on_timeout!r} — erlaubt: send, cancel"
            )

        busy_policy = (_first_env(env, "NCC_VOICE_BUSY_POLICY") or "queue").strip().lower()
        if busy_policy not in ("queue", "feedback", "drop"):
            raise ValueError(
                f"NCC_VOICE_BUSY_POLICY: {busy_policy!r} — erlaubt: queue, feedback, drop"
            )

        return cls(
            endpoint=endpoint,
            api_key=_load_api_key(env),
            api_header_name=_first_env(
                env, "NCC_VOICE_API_HEADER_NAME", "NCC_ASSISTANT_API_HEADER_NAME"
            ),
            language=language,
            stt_model=stt_model,
            stt_path=stt_path,
            stt_timeout=stt_timeout,
            tts_model=tts_model,
            tts_voice=tts_voice,
            tts_path=tts_path,
            tts_response_format=tts_response_format,
            tts_playback=tts_playback,
            tts_enable=tts_enable,
            wake_word_engine=engine,
            wake_word_model=_first_env(env, "NCC_VOICE_WAKEWORD_MODEL") or "hey_jarvis",
            wake_word_model_file=_first_env(env, "NCC_VOICE_WAKEWORD_MODEL_FILE"),
            wake_word_sensitivity=sensitivity,
            vad_aggressiveness=int(_first_env(env, "NCC_VOICE_VAD_AGGRESSIVENESS") or "2"),
            vad_silence_ms=int(_first_env(env, "NCC_VOICE_VAD_SILENCE_MS") or "800"),
            vad_max_seconds=int(_first_env(env, "NCC_VOICE_VAD_MAX_SECONDS") or "15"),
            confirm_enabled=confirm_enabled,
            confirm_timeout=confirm_timeout,
            confirm_on_timeout=confirm_on_timeout,
            busy_policy=busy_policy,
            socket_path=socket_path,
            agent_harness=_first_env(env, "NCC_VOICE_AGENT_HARNESS"),
            bins=bins,
        )


def _default_socket_path() -> str:
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        return str(Path(xdg) / "ncc-voice.sock")
    return f"/run/user/{os.getuid()}/ncc-voice.sock"