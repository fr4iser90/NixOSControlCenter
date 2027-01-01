"""Own vs. imported sessions stay apart (owner, 2027-01-01).

Two failure modes this pins down:

* A listing that mixes own assistant chats with imported Qwen Code sessions, so
  the operator cannot tell which chat is his and which one belongs to another
  tool.
* The origin marker being dropped by the next write. Every surface rewrites a
  session through a freshly built dict (`ChatSession.persist` and friends), so a
  caller that forgets the key would silently turn an imported chat into an own
  one — the bug that made `qwen_session_id` disappear after the first send.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "nixos/modules/specialized/ncc-assistant"
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

from core.runtime.history import (  # noqa: E402
    SOURCE_NCC,
    SOURCE_QWEN,
    list_sessions,
    load_session,
    save_session,
)


def _msgs(*roles: str) -> list[dict[str, str]]:
    return [{"role": r, "content": f"{r}-text"} for r in roles]


def test_default_source_is_own_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    save_session({"id": "plain", "title": "plain", "messages": _msgs("user")})
    entry = list_sessions()[0]
    assert entry["id"] == "plain"
    assert entry["source"] == SOURCE_NCC


def test_listing_filters_by_source(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    save_session({"id": "own", "title": "own", "messages": _msgs("user")})
    save_session(
        {
            "id": "imported",
            "title": "imported",
            "messages": _msgs("user", "assistant"),
            "source": SOURCE_QWEN,
            "qwen_session_id": "qwen-abc",
        }
    )

    assert [s["id"] for s in list_sessions(source=SOURCE_NCC)] == ["own"]
    assert [s["id"] for s in list_sessions(source=SOURCE_QWEN)] == ["imported"]
    # Unfiltered listing still sees both — the CLI/companion paths stay complete.
    assert {s["id"] for s in list_sessions()} == {"own", "imported"}


def test_rewrite_without_source_keeps_the_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    save_session(
        {
            "id": "imported",
            "title": "imported",
            "messages": _msgs("user"),
            "source": SOURCE_QWEN,
            "qwen_session_id": "qwen-abc",
        }
    )

    # Exactly what `ChatSession.persist` sends: no `source` key at all.
    save_session(
        {
            "id": "imported",
            "title": "imported (renamed)",
            "messages": _msgs("user", "assistant", "user"),
        }
    )

    data = load_session("imported")
    assert data is not None
    assert data["source"] == SOURCE_QWEN
    assert data["title"] == "imported (renamed)"
    assert [s["id"] for s in list_sessions(source=SOURCE_QWEN)] == ["imported"]


def test_explicit_source_wins_over_the_stored_one(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    save_session({"id": "own", "title": "own", "messages": _msgs("user")})
    save_session({"id": "own", "title": "own", "messages": _msgs("user"), "source": SOURCE_QWEN})
    assert load_session("own")["source"] == SOURCE_QWEN
    assert list_sessions(source=SOURCE_NCC) == []


def test_unreadable_previous_file_does_not_break_the_write(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = tmp_path / "ncc-assistant" / "sessions" / "broken.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")

    save_session({"id": "broken", "title": "broken", "messages": _msgs("user")})

    assert load_session("broken")["source"] == SOURCE_NCC