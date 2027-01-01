"""Qwen-Code-Session-Import in den Assistant (Owner, 2027-01-01).

Qwen Code legt jede Session als ``~/.qwen/projects/<slug>/chats/<id>.jsonl`` ab
(nebenbei ``<id>.title.json`` / ``<id>.cwd.json``). Dieses Modul liest diese
Struktur und wandelt sie in die Assistant-Nachrichtenform ``{role, content}``,
damit eine bestehende qwen-Session als Verlauf im Assistant auftaucht und
fortgesetzt werden kann, inklusive des Workspace-Wissens aus dem Transcript.

Reine Lesepfade — es wird nichts an qwen geschrieben.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

QWEN_CHATS = Path.home() / ".qwen" / "projects"


def _first_event(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            line = fh.readline()
        return json.loads(line) if line.strip() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def list_qwen_sessions(limit: int = 40) -> list[dict[str, str]]:
    """Alle qwen-Sessions (neueste zuerst) mit Titel, Startzeit und cwd."""
    out: list[dict[str, str]] = []
    paths = sorted(
        QWEN_CHATS.glob("*/chats/*.jsonl"),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True,
    )
    for jl in paths:
        if jl.name.endswith(".ledger.jsonl"):
            continue
        sid = jl.name[: -len(".jsonl")]
        first = _first_event(jl)
        title = _read_json(jl.parent / f"{sid}.title.json").get("displayName") or ""
        out.append(
            {
                "id": sid,
                "title": str(title) or sid,
                "started": str(first.get("timestamp", "")),
                "cwd": str(first.get("cwd", "")),
            }
        )
        if len(out) >= limit:
            break
    return out


def import_messages(session_id: str) -> list[dict[str, str]]:
    """User/Assistant-Text einer qwen-Session als Assistant-Nachrichten."""
    for jl in QWEN_CHATS.glob(f"*/chats/{session_id}.jsonl"):
        msgs: list[dict[str, str]] = []
        try:
            fh = jl.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("type") not in ("user", "assistant"):
                    continue
                parts = (ev.get("message") or {}).get("parts") or []
                text = "".join(
                    p.get("text", "")
                    for p in parts
                    if isinstance(p, dict) and p.get("text")
                )
                if text.strip():
                    msgs.append({"role": ev["type"], "content": text})
        if msgs:
            return msgs
    return []