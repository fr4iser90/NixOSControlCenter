"""Vertrag für Transkript-Adapter — ein Harness liest seinen Verlauf auf seine Art.

Zwei Schichten, die getrennt bleiben:

* **Transcript-Adapter** (hier) liest und deutet — welche Sessions gibt es,
  welcher Verlauf, in welchem Ordner lief er.
* **Harness-Adapter** (``harness/``) redet — schickt einen Turn und streamt
  Events zurück.

Verknüpft werden beide über den Quell-Schlüssel ``source``
(``native`` / ``qwen`` / ``claude``), den die History-Einträge schon tragen
(``core.runtime.history``). Ein drittes Harness braucht deshalb nur hier eine
Deutungsregel und dort eine Senderegel — der Rest der App kennt nur den
Vertrag.

Die Nachrichten, die ``load`` liefert, sind Assistant-Nachrichten:
``role``/``content``, dazu ``thinking`` (reiner Anzeige-Schlüssel),
``tool_calls`` und ``role: tool``-Antworten. Genau das ist das Format, in dem
``ChatSession`` und der Feed schon arbeiten.
"""

from __future__ import annotations

from typing import Any, Protocol

from harness.types import HarnessInfo


class TranscriptAdapter(Protocol):
    """Was von einem Transkript-Adapter bekannt sein muss."""

    name: str
    label: str

    def probe(self) -> HarnessInfo:
        """Ist dieses Harness überhaupt installiert?"""
        ...

    def list_sessions(self, limit: int = 40) -> list[dict[str, Any]]:
        """Neueste Sessions zuerst, mit ``id``, ``title``, ``started``, ``cwd``."""
        ...

    def load(self, session_id: str) -> list[dict[str, Any]]:
        """Der Verlauf als Assistant-Nachrichten — leer, wenn nichts tauglich ist."""
        ...

    def cwd_of(self, session_id: str) -> str:
        """Der Ordner, in dem die Session lief — dafür ist Resume überhaupt möglich."""
        ...

    def supports_resume(self) -> bool:
        """Kann ein Turn in diese Session hineingesprochen werden?"""
        ...