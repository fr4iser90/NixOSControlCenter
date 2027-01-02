"""Transkript-Adapter für Claude Code — Skelett (Owner, 2027-01-02).

Claude Code legt seine Sessions als ``~/.claude/projects/<slug>/<id>.jsonl`` ab.
Gemessen an einer echten Datei (329 Zeilen, Claude Code 2.1.308) ist das **kein**
Part-Format wie bei qwen, sondern eine Record-Flut mit Baum:

* 14 Record-Typen stehen neben ``user``/``assistant`` herum: ``mode``,
  ``permission-mode``, ``attachment``, ``file-history-snapshot``, ``atis-latch``,
  ``last-prompt``, ``queue-operation``, ``cost-state``, ``system`` …
* ``parentUuid`` + ``isSidechain``: Subagenten hängen als Zweig am Baum, nicht
  als Zeile hinter der Mutter.
* Tool-Ergebnisse liegen in ``toolUseResult`` und ``wireToolInputs``, nicht in
  einem Part.
* Nutzerwiederionen tragen Befehlseingebungen als XML (``<command-name>``,
  ``<local-command-caveat>``) — als Verlauf gehört das nicht in die Antwort.

Bewusst noch nicht gebaut: ``load``. Listen und Auflösen gehen schon, weil sie
billig und ehrlich sind; eine Deutungsregel, die Sidechains, Compaction und
Befehlseingebungen korrekt zusammensetzt, ist der eigentliche Posten und kommt,
wenn ein zweites Harness gebraucht wird.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from harness.types import HarnessInfo

CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"


def _first_talking_event(path: Path) -> dict[str, Any]:
    """Erster Record mit Inhalt — die ersten Zeilen sind Snapshot und Modus."""
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("cwd"):
                    return data
    except OSError:
        return {}
    return {}


def _title_from(path: Path) -> str:
    """Titel aus der ersten echten Frage — Befehle sind kein Titel."""
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict) or data.get("type") != "user":
                    continue
                text = _text_of(data.get("message"))
                text = text.strip()
                if text and not text.startswith("<"):
                    return text[:72]
    except OSError:
        return ""
    return ""


def _text_of(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        bits = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                bits.append(block["text"])
        return "\n".join(bits)
    return ""


class ClaudeAdapter:
    """``TranscriptAdapter`` für Claude Code — Liste ja, Deutung noch nicht."""

    name = "claude"
    label = "Claude Code"

    def probe(self) -> HarnessInfo:
        binary = shutil.which("claude")
        if not binary:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                available=False,
                detail="claude not on PATH",
            )
        return HarnessInfo(
            name=self.name,
            label=self.label,
            available=True,
            detail=f"binary: {binary} · sessions: {CLAUDE_PROJECTS}",
        )

    def list_sessions(self, limit: int = 40) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        paths = sorted(
            CLAUDE_PROJECTS.glob("*/*.jsonl"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        for jl in paths:
            sid = jl.stem
            first = _first_talking_event(jl)
            out.append(
                {
                    "id": sid,
                    "title": _title_from(jl) or sid,
                    "started": str(first.get("timestamp") or ""),
                    "cwd": str(first.get("cwd") or ""),
                }
            )
            if len(out) >= limit:
                break
        return out

    def load(self, session_id: str) -> list[dict[str, Any]]:
        raise NotImplementedError(
            "Claude-Transkripte werden noch nicht gedeutet — es fehlt die Regel "
            "für Sidechains, toolUseResult und Befehlseingebungen. "
            "Siehe transcript/claude.py."
        )

    def cwd_of(self, session_id: str) -> str:
        for jl in CLAUDE_PROJECTS.glob(f"*/{session_id}.jsonl"):
            return str(_first_talking_event(jl).get("cwd") or "")
        return ""

    def supports_resume(self) -> bool:
        # `claude --resume <session-id>` existiert (2.1.308), aber bis `load`
        # steht wäre Weiterschreden ein Blindflug: der Verlauf, den NCC zeigt,
        # und der, den claude weiterschreibt, wären zwei verschiedene Dinge.
        return False