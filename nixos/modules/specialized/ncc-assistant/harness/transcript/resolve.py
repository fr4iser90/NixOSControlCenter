"""Transkript-Adapter finden — nach Name oder nach dem ``source``-Schlüssel.

Das Muster ist bewusst dasselbe wie ``harness/resolve.py``: eine Liste
bekannter Adapter und ein ``get(name)``. Neu kommt dazu, dass hier auch der
umgekehrte Weg gefragt ist — aus dem Quell-Schlüssel eines History-Eintrags
(``native`` / ``qwen`` / ``claude``) zum Adapter, der seinen Verlauf deuten kann.
"""

from __future__ import annotations

from harness.transcript.claude import ClaudeAdapter
from harness.transcript.qwen import QwenAdapter
from harness.transcript.types import TranscriptAdapter

#: ``source`` in den History-Einträgen → Adapter-Name. ``native`` schreibt
#: NCC selbst, deshalb hat es keinen Transkript-Adapter.
_SOURCE_TO_ADAPTER = {
    "qwen": "qwen",
    "claude": "claude",
}


def adapters() -> list[TranscriptAdapter]:
    return [QwenAdapter(), ClaudeAdapter()]


def get(name: str | None) -> TranscriptAdapter | None:
    wanted = str(name or "").strip().lower()
    if not wanted:
        return None
    for adapter in adapters():
        if adapter.name == wanted:
            return adapter
    return None


def for_source(source: str | None) -> TranscriptAdapter | None:
    """Der Adapter, der die Sessions dieser Quelle liest — None für ``native``."""
    return get(_SOURCE_TO_ADAPTER.get(str(source or "").strip().lower(), ""))


def available_names() -> list[str]:
    """Adapter, deren Harness tatsächlich installiert ist."""
    return [a.name for a in adapters() if a.probe().available]