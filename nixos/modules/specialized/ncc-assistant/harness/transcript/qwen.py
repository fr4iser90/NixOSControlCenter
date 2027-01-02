"""Transkript-Adapter für Qwen Code (Owner, 2027-01-01).

Qwen Code legt jede Session als ``~/.qwen/projects/<slug>/chats/<id>.jsonl`` ab
(nebenbei ``<id>.title.json`` / ``<id>.cwd.json``). Dieses Modul liest diese
Struktur und wandelt sie in die Assistant-Nachrichtenform ``{role, content}``,
damit eine bestehende qwen-Session als Verlauf im Assistant auftaucht und
fortgesetzt werden kann, inklusive des Workspace-Wissens aus dem Transcript.

Was mitkommt (Owner, 2027-01-01: „das thinking nicht korrekt erkannt")
----------------------------------------------------------------------
Ein qwen-Part trägt sein Denken im Flag ``thought`` — wer alle Parts
einfach verkettet, zeigt Gedankengang und Antwort als einen Text. Gemessen
über acht echte Sessions: 2847 Denk-Parts, davon **1514 in Tool-Runden ohne
Antworttext**. Die Tool-Runden wurden deshalb gleich mitimportiert
(``functionCall`` → ``tool_calls``, ``tool_result`` → Tool-Nachricht), sonst
bliebe über der Hälfte des Denkens auf der Strecke.

Tool-Ausgaben werden auf ``RESULT_LIMIT`` Zeichen gekürzt: als Verlauf braucht
niemand das Shell-Protokoll, und die größte echte Session wiegt 193 MB.

Reine Lesepfade — dieses Modul schreibt nichts an qwen. Weiterschreiben
heißt hier: ein Turn geht an ``qwen --resume <id>`` (``harness/qwen.py``), und
qwen schreibt seine eigene Datei.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from harness.types import HarnessInfo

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


#: Zeichenobergrenze fuer eine importierte Tool-Ausgabe.
RESULT_LIMIT = 4000

_TRUNCATED = "\n\n… [im Import gekürzt — volle Ausgabe liegt in qwen's Transcript]"


def _result_text(response: Any) -> str:
    """Tool-Ausgabe aus ``functionResponse.response`` ziehen."""
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        for key in ("output", "text", "content", "result"):
            val = response.get(key)
            if isinstance(val, str) and val:
                return val
        if response:
            try:
                return json.dumps(response, ensure_ascii=False)
            except (TypeError, ValueError):
                return ""
    return ""


def _clip(text: str) -> str:
    if len(text) <= RESULT_LIMIT:
        return text
    return text[:RESULT_LIMIT] + _TRUNCATED


def import_messages(session_id: str) -> list[dict[str, Any]]:
    """Verlauf einer qwen-Session als Assistant-Nachrichten.

    Ein Assistant-Part wird aufgeteilt in Denken (``thought``-Flag → Schlüssel
    ``thinking``), Antworttext (``content``) und Tool-Aufrufe
    (``tool_calls``). ``thinking`` ist ein reiner Anzeige-Schlüssel: der
    API-Pfad baut seine Nachricht aus ``role``/``content``/``tool_calls`` neu
    und gibt ihn deshalb nicht mit in die Anfrage.
    """
    for jl in QWEN_CHATS.glob(f"*/chats/{session_id}.jsonl"):
        msgs: list[dict[str, Any]] = []
        #: Nur Ergebnisse von Aufrufen, die wir selbst importiert haben —
        #: eine verwaiste Tool-Nachricht lässt die nächste Anfrage scheitern.
        seen_calls: set[str] = set()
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
                kind = ev.get("type")
                if kind not in ("user", "assistant", "tool_result"):
                    continue
                parts = (ev.get("message") or {}).get("parts") or []
                if kind == "tool_result":
                    for p in parts:
                        if not isinstance(p, dict):
                            continue
                        resp = p.get("functionResponse")
                        if not isinstance(resp, dict):
                            continue
                        call_id = str(resp.get("id") or "")
                        if call_id and call_id not in seen_calls:
                            continue
                        msgs.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "name": str(resp.get("name") or "tool"),
                                "content": _clip(_result_text(resp.get("response"))),
                            }
                        )
                    continue
                thought: list[str] = []
                answer: list[str] = []
                calls: list[dict[str, Any]] = []
                for p in parts:
                    if not isinstance(p, dict):
                        continue
                    call = p.get("functionCall")
                    if isinstance(call, dict):
                        name = str(call.get("name") or "")
                        if not name:
                            continue
                        call_id = str(call.get("id") or f"{name}_{len(calls)}")
                        seen_calls.add(call_id)
                        calls.append(
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(
                                        call.get("args") or {}, ensure_ascii=False
                                    ),
                                },
                            }
                        )
                        continue
                    text = p.get("text")
                    if not isinstance(text, str) or not text:
                        continue
                    (thought if p.get("thought") else answer).append(text)
                msg: dict[str, Any] = {"role": kind, "content": "".join(answer)}
                thinking = "".join(thought)
                if kind == "assistant":
                    if thinking.strip():
                        msg["thinking"] = thinking
                    if calls:
                        msg["tool_calls"] = calls
                if not msg["content"].strip() and not msg.get("tool_calls"):
                    # Reiner Gedankengang ohne Antwort und ohne Aufruf hat im
                    # Verlauf nichts zu stehen — und eine leere Assistant-
                    # Nachricht würde in jede weitere Anfrage mitwandern.
                    continue
                msgs.append(msg)
        if msgs:
            return msgs
    return []


def _session_path(session_id: str) -> Path | None:
    for jl in QWEN_CHATS.glob(f"*/chats/{session_id}.jsonl"):
        return jl
    return None


class QwenAdapter:
    """``TranscriptAdapter`` für Qwen Code — liest, was qwen selbst ablegt."""

    name = "qwen"
    label = "Qwen Code"

    def probe(self) -> HarnessInfo:
        binary = shutil.which("qwen")
        if not binary:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                available=False,
                detail="qwen not on PATH",
            )
        return HarnessInfo(
            name=self.name,
            label=self.label,
            available=True,
            detail=f"binary: {binary} · sessions: {QWEN_CHATS}",
        )

    def list_sessions(self, limit: int = 40) -> list[dict[str, Any]]:
        return list_qwen_sessions(limit)

    def load(self, session_id: str) -> list[dict[str, Any]]:
        return import_messages(session_id)

    def cwd_of(self, session_id: str) -> str:
        """Ordner der Session — ohne ihn findet ``qwen --resume`` sie nicht.

        Gemessen 2027-01-02 (qwen 0.30.6): von einem fremden Verzeichnis aus
        antwortet qwen „No saved session found with ID …". Sessions sind pro
        Projektordner genamespaced; ``<id>.cwd.json`` nennt ihn.
        """
        jl = _session_path(session_id)
        if jl is None:
            return ""
        sidecar = _read_json(jl.parent / f"{session_id}.cwd.json")
        cwd = str(sidecar.get("cwd") or "")
        if cwd:
            return cwd
        return str(_first_event(jl).get("cwd") or "")

    def supports_resume(self) -> bool:
        return shutil.which("qwen") is not None