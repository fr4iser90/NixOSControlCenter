"""Transkript-Adapter — ein Harness liest seinen Verlauf auf seine Art.

Siehe ``transcript/types.py`` für den Vertrag und den Unterschied zum
Harness-Adapter (``harness/``), der einen Turn schickt.
"""

from __future__ import annotations

from harness.transcript.claude import ClaudeAdapter
from harness.transcript.qwen import QwenAdapter
from harness.transcript.resolve import adapters, for_source, get
from harness.transcript.types import TranscriptAdapter

__all__ = [
    "ClaudeAdapter",
    "QwenAdapter",
    "TranscriptAdapter",
    "adapters",
    "for_source",
    "get",
]