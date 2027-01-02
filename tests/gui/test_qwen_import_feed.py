#!/usr/bin/env python3
"""Qwen-Code-Import: Denken und Tool-Runden dürfen nicht verschmelzen.

Ein qwen-Part trägt sein Denken im Flag ``thought``. Der alte Importer hat
alle Parts verkettet — Gedankengang und Antwort standen als ein Text im Feed,
und die Tool-Runden (53 % der Denk-Parts, gemessen) fehlten komplett.

  python3 tests/gui/test_qwen_import_feed.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ASSISTANT_PY = REPO / "nixos/modules/specialized/ncc-assistant"

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _event(kind: str, parts: list[dict]) -> str:
    return json.dumps({"type": kind, "message": {"role": "user" if kind == "user" else "assistant",
                                                 "parts": parts}})


TRANSCRIPT = "\n".join(
    [
        _event("user", [{"text": "Was hat der Importer kaputt gemacht?"}]),
        _event("assistant", [
            {"text": "Ich schaue mir den Part-Parser an.", "thought": True},
            {"text": "Der Importer wirft das Denken weg."},
        ]),
        _event("assistant", [
            {"text": "Jetzt die Tool-Runde prüfen.", "thought": True},
            {"functionCall": {"id": "call_1", "name": "read_file",
                              "args": {"path": "/tmp/x"}}},
        ]),
        json.dumps({"type": "tool_result", "message": {"role": "user", "parts": [
            {"functionResponse": {"id": "call_1", "name": "read_file",
                                  "response": {"output": "x" * 9000}}},
        ]}}),
        # Verwaist: zu diesem Aufruf wurde nichts importiert.
        json.dumps({"type": "tool_result", "message": {"role": "user", "parts": [
            {"functionResponse": {"id": "call_fremd", "name": "read_file",
                                  "response": {"output": "verwaist"}}},
        ]}}),
        _event("assistant", [
            {"text": "Nur Gedanke, keine Antwort, kein Aufruf.", "thought": True},
        ]),
        _event("assistant", [{"text": "Fertig."}]),
    ]
) + "\n"


class QwenImportFeedTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not available")
        if str(ASSISTANT_PY) not in sys.path:
            sys.path.insert(0, str(ASSISTANT_PY))
        home = Path(tempfile.mkdtemp(prefix="ncc-qwen-import-"))
        # Echte Struktur: <projects>/<slug>/chats/<id>.jsonl
        chats = home / "projects" / "demo-slug" / "chats"
        chats.mkdir(parents=True)
        (chats / "demo.jsonl").write_text(TRANSCRIPT, encoding="utf-8")
        (chats / "demo.ledger.jsonl").write_text("", encoding="utf-8")

        from harness.transcript import qwen as qwen_import
        from window import qwen_import as shim

        # Die Deutungsregel lebt im Adapter; ``window.qwen_import`` ist nur noch
        # ein Shim. Gestapelt wird die Quelle des Adapters — sonst hätte der
        # Test die echte ~/.qwen des Rechners unter sich.
        self._orig = qwen_import.QWEN_CHATS
        qwen_import.QWEN_CHATS = home / "projects"
        self.qwen_import = shim
        self._adapter = qwen_import

        self.app = QApplication.instance() or QApplication([])
        from core.runtime.session import ChatSession
        from core.store.config import Settings
        from window.app import ChatPage, ConfirmBridge

        os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="ncc-qwen-cfg-")
        session = ChatSession.create(
            Settings.from_env(client_mode="chat"),
            interactive_auth=False,
            refresh_models=False,
        )
        self.page = ChatPage(session, ConfirmBridge())
        self.page.session.persist = lambda: None
        self.page.sidebar.refresh = lambda *a, **k: None
        self.page._maybe_refresh_transcript = lambda: None
        self.page._invalidate_ctx = lambda: None
        self.view = self.page.feed_view
        self.pump()

    def tearDown(self) -> None:
        self._adapter.QWEN_CHATS = self._orig
        self.page.close()
        self.app.processEvents()

    def pump(self, rounds: int = 6) -> None:
        for _ in range(rounds):
            self.app.processEvents()

    # ------------------------------------------------------------ Nachrichten

    def test_thinking_is_a_separate_key_not_appended_text(self):
        msgs = self.qwen_import.import_messages("demo")
        first = next(m for m in msgs if m.get("thinking"))
        self.assertEqual(first["content"], "Der Importer wirft das Denken weg.")
        self.assertEqual(first["thinking"], "Ich schaue mir den Part-Parser an.")

    def test_tool_rounds_come_with_call_and_result(self):
        msgs = self.qwen_import.import_messages("demo")
        tool_round = next(m for m in msgs if m.get("tool_calls"))
        self.assertEqual(tool_round["tool_calls"][0]["function"]["name"], "read_file")
        result = next(m for m in msgs if m.get("role") == "tool")
        self.assertEqual(result["tool_call_id"], "call_1")

    def test_tool_output_is_clipped(self):
        result = next(m for m in self.qwen_import.import_messages("demo")
                      if m.get("role") == "tool")
        self.assertLess(len(result["content"]), 5000)
        self.assertIn("gekürzt", result["content"])

    def test_orphan_tool_result_is_dropped(self):
        ids = [m["tool_call_id"] for m in self.qwen_import.import_messages("demo")
               if m.get("role") == "tool"]
        self.assertEqual(ids, ["call_1"])

    def test_thought_without_answer_and_call_stays_out(self):
        for msg in self.qwen_import.import_messages("demo"):
            self.assertNotIn("Nur Gedanke", str(msg.get("content")))

    # ------------------------------------------------------------------- Feed

    def test_the_feed_shows_a_thinking_row_before_the_answer(self):
        from window.feed_view import KIND_BUBBLE, KIND_THINKING, KIND_TOOL

        self.page.session.messages = self.qwen_import.import_messages("demo")
        self.page._replay_history_bubbles()
        self.pump()
        kinds = [row.kind for row in self.view.rows()]
        self.assertEqual(
            kinds,
            [KIND_BUBBLE, KIND_THINKING, KIND_BUBBLE, KIND_THINKING, KIND_TOOL,
             KIND_BUBBLE],
        )

    def test_a_thinking_row_renders_as_a_collapsed_block(self):
        from window.feed_view import KIND_THINKING

        self.page.session.messages = self.qwen_import.import_messages("demo")
        self.page._replay_history_bubbles()
        self.pump()
        idx = next(i for i, r in enumerate(self.view.rows()) if r.kind == KIND_THINKING)
        widget = self.view.widget_for(idx)
        self.assertIsNotNone(widget, "Denk-Zeile liegt ausserhalb des Viewports")
        self.assertIn("Ich schaue mir den Part-Parser an.", widget._text)
        self.assertFalse(widget._toggle.isChecked(), "importiert bleibt zugeklappt")


if __name__ == "__main__":
    unittest.main(verbosity=2)