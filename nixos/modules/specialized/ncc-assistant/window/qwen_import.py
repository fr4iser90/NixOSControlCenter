"""Kompatibilitätshalter — der Qwen-Import lebt in ``transcript/qwen.py``.

Die Leseregeln für Qwen-Transkripte sind eine Adapter-Sache geworden
(``transcript/types.py``). Diese Datei hält die alten Namen am Leben, damit
bestehende Aufrufer und Tests stehen bleiben; wer neu anfängt, nimmt
``transcript.get("qwen")``.
"""

from __future__ import annotations

from harness.transcript.qwen import (  # noqa: F401
    QWEN_CHATS,
    QwenAdapter,
    import_messages,
    list_qwen_sessions,
)

__all__ = ["QWEN_CHATS", "QwenAdapter", "import_messages", "list_qwen_sessions"]