"""Transkript-Adapter: eine Deutungsregel pro Harness (owner, 2027-01-02).

Warum das überhaupt eine Schicht ist: der Qwen-Tab las eine **Kopie** im
Assistant-Store. Gemessen stand in einer 19:49 importierten Session keine
einzige Denk- oder Tool-Zeile mehr (1 297 Nachrichten, Schlüssel nur
``role``/``content``), obwohl dieselbe Qwen-Datei 1 499 Denk-Parts trug —
die Kopie war älter als der Importier-Fix und altert weiter, weil die
Qwen-Datei läuft. Gelesen wird deshalb bei der Quelle.

Was hier festgehalten wird:

* Der Vertrag — jeder Adapter liefert dieselben vier Dinge, sonst kann die
  App nicht wissen, ob sie bei qwen oder bei einem anderen Harness ist.
* ``cwd_of`` — ohne den Ordner findet ``qwen --resume`` die Session nicht.
  Gemessen 2027-01-02 (qwen 0.30.6): von einem fremden Verzeichnis aus
  kommt „No saved session found with ID …".
* Claude ist Skelett: ``load`` verweigert statt halbe Transkripte zu liefern.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "nixos/modules/specialized/ncc-assistant"
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

from harness.transcript import claude as claude_mod  # noqa: E402
from harness.transcript import qwen as qwen_mod  # noqa: E402
from harness.transcript.resolve import adapters, for_source, get  # noqa: E402


def _qwen_tree(tmp_path: Path, session_id: str, cwd: str) -> Path:
    """Eine qwen-Projektstruktur mit einer Session, wie qwen sie ablegt."""
    chats = tmp_path / "projects" / "-tmp-probe" / "chats"
    chats.mkdir(parents=True)
    path = chats / f"{session_id}.jsonl"
    records = [
        {"type": "user", "timestamp": "2027-01-02T09:57:58.000Z", "cwd": cwd,
         "message": {"parts": [{"text": "frage eins"}]}},
        # qwen trägt den Gedankengang im ``text`` und kennzeichnet ihn mit
        # ``thought: true`` — gemessen an einer echten Session.
        {"type": "assistant", "timestamp": "2027-01-02T09:58:00.000Z", "cwd": cwd,
         "message": {"parts": [{"text": "denke kurz", "thought": True},
                               {"text": "antwort eins"}]}},
        {"type": "assistant", "timestamp": "2027-01-02T09:58:05.000Z", "cwd": cwd,
         "message": {"parts": [
             {"functionCall": {"id": "c1", "name": "read_file", "args": {"p": "/"}}},
             {"text": "weiter", "thought": True}]}},
        {"type": "tool_result", "timestamp": "2027-01-02T09:58:06.000Z", "cwd": cwd,
         "message": {"parts": [
             {"functionResponse": {"id": "c1", "name": "read_file",
                                   "response": {"output": "inhalt"}}}]}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    (chats / f"{session_id}.cwd.json").write_text(
        json.dumps({"version": 1, "cwd": cwd}), encoding="utf-8"
    )
    return tmp_path / "projects"


@pytest.fixture
def qwen_home(tmp_path, monkeypatch):
    tree = _qwen_tree(tmp_path, "sid-1", "/home/person/projekt")
    monkeypatch.setattr(qwen_mod, "QWEN_CHATS", tree)
    return tree


def test_adapter_contract_is_the_same_for_every_harness():
    for adapter in adapters():
        assert adapter.name and adapter.label
        assert isinstance(adapter.probe().available, bool)
        assert isinstance(adapter.list_sessions(1), list)
        assert isinstance(adapter.cwd_of("gibt-es-nicht"), str)
        assert isinstance(adapter.supports_resume(), bool)


def test_for_source_maps_the_history_marker():
    assert for_source("qwen") is not None
    assert for_source("qwen").name == "qwen"
    # Eigene Chats schreibt NCC selbst — dafür gibt es keinen Adapter.
    assert for_source("ncc") is None
    assert for_source(None) is None
    assert get("qwen") is not None


def test_qwen_load_keeps_thinking_tools_and_answers(qwen_home):
    messages = qwen_mod.import_messages("sid-1")
    roles = [m["role"] for m in messages]
    assert roles == ["user", "assistant", "assistant", "tool"]
    thinking = [m for m in messages if m.get("thinking")]
    assert thinking, "Denken ist verloren gegangen"
    calls = [m for m in messages if m.get("tool_calls")]
    assert calls and calls[0]["tool_calls"][0]["function"]["name"] == "read_file"
    tool = next(m for m in messages if m["role"] == "tool")
    assert tool["content"] == "inhalt"


def test_qwen_adapter_serves_the_same_messages_as_the_function(qwen_home):
    adapter = qwen_mod.QwenAdapter()
    assert adapter.load("sid-1") == qwen_mod.import_messages("sid-1")
    assert [s["id"] for s in adapter.list_sessions()] == ["sid-1"]


def test_qwen_cwd_comes_from_the_sidecar(qwen_home):
    """Ohne cwd findet ``qwen --resume`` die Session nicht — daher hier."""
    assert qwen_mod.QwenAdapter().cwd_of("sid-1") == "/home/person/projekt"


def test_qwen_cwd_falls_back_to_the_first_record(qwen_home, monkeypatch, tmp_path):
    """Nicht jede Session hat die Nebendatei — der erste Record nennt den Ort."""
    sidecar = qwen_home / "-tmp-probe" / "chats" / "sid-1.cwd.json"
    assert sidecar.exists(), "Test greift nicht mehr — es gibt keinen Sidecar"
    sidecar.unlink()
    monkeypatch.setattr(qwen_mod, "_read_json", lambda _p: {})
    assert qwen_mod.QwenAdapter().cwd_of("sid-1") == "/home/person/projekt"


def test_unknown_session_reads_empty_instead_of_failing(qwen_home):
    adapter = qwen_mod.QwenAdapter()
    assert adapter.load("gibt-es-nicht") == []
    assert adapter.cwd_of("gibt-es-nicht") == ""


def test_claude_lists_but_refuses_to_guess(tmp_path, monkeypatch):
    """Skett: Listen geht billig, eine halbe Deutung wäre schlimmer als keine."""
    projects = tmp_path / "claude" / "projects" / "-tmp-probe"
    projects.mkdir(parents=True)
    (projects / "abc.jsonl").write_text(
        "\n".join(
            json.dumps(r)
            for r in [
                {"type": "mode", "mode": "default"},
                {"type": "user", "timestamp": "2027-01-02T10:00:00.000Z",
                 "cwd": "/home/person/projekt",
                 "message": {"role": "user", "content": "erste echte frage"}},
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(claude_mod, "CLAUDE_PROJECTS", tmp_path / "claude" / "projects")
    adapter = claude_mod.ClaudeAdapter()
    listed = adapter.list_sessions()
    assert [s["id"] for s in listed] == ["abc"]
    assert listed[0]["title"] == "erste echte frage"
    assert listed[0]["cwd"] == "/home/person/projekt"
    assert adapter.cwd_of("abc") == "/home/person/projekt"
    with pytest.raises(NotImplementedError):
        adapter.load("abc")
    assert adapter.supports_resume() is False


def test_claude_title_skips_command_wrappers(tmp_path, monkeypatch):
    """``<command-name>/clear`` ist kein Titel — sonst heißt jede Session „/clear"."""
    projects = tmp_path / "claude" / "projects" / "-tmp-probe"
    projects.mkdir(parents=True)
    (projects / "def.jsonl").write_text(
        "\n".join(
            json.dumps(r)
            for r in [
                {"type": "user", "message": {"content": "<command-name>/clear</command-name>"}},
                {"type": "user", "cwd": "/tmp", "message": {"content": "echte frage"}},
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(claude_mod, "CLAUDE_PROJECTS", tmp_path / "claude" / "projects")
    assert claude_mod.ClaudeAdapter().list_sessions()[0]["title"] == "echte frage"


def test_old_import_module_still_answers(tmp_path, monkeypatch):
    """``window.qwen_import`` ist ein Shim — bestehende Aufrufer bleiben gültig."""
    from window import qwen_import

    tree = _qwen_tree(tmp_path, "sid-9", "/tmp/irgendwo")
    monkeypatch.setattr(qwen_mod, "QWEN_CHATS", tree)
    assert qwen_import.import_messages("sid-9")
    assert qwen_import.list_qwen_sessions()[0]["id"] == "sid-9"