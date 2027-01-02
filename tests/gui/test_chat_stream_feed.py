#!/usr/bin/env python3
"""Live-Stream im virtuellen Feed: Zeilen, Pins und In-place-Updates.

Der Umbau auf ``window/feed_view.py`` hat jeden Streaming-Zweig von
``ChatPage.on_event`` umbauen müssen — aus Widget-Verweisen wurden
Zeilen-Indizes. Ohne Test hieße das: nicht nachgewiesen. Hier läuft ein
kompletter Turn (Denken → Antwort-Tokens → Tool → Tool-Ergebnis → done)
durch die echten Handler, und zwar gegen die echte ``ChatPage``.

  python3 tests/gui/test_chat_stream_feed.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ASSISTANT_PY = REPO / "nixos/modules/specialized/ncc-assistant"

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class _QtCase(unittest.TestCase):
    def setUpQt(self) -> None:
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not available")
        if str(ASSISTANT_PY) not in sys.path:
            sys.path.insert(0, str(ASSISTANT_PY))
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="ncc-stream-"))
        os.environ["XDG_CONFIG_HOME"] = str(self._tmp_dir)
        self.app = QApplication.instance() or QApplication([])


class StreamFeedTests(_QtCase):
    def setUp(self) -> None:
        self.setUpQt()
        from core.runtime.session import ChatSession
        from core.store.config import Settings
        from window.app import ChatPage, ConfirmBridge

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
        self.page.close()
        self.app.processEvents()

    def pump(self, rounds: int = 6) -> None:
        for _ in range(rounds):
            self.app.processEvents()

    def kinds(self) -> list[str]:
        return [row.kind for row in self.view.rows()]

    # ------------------------------------------------------------ Denk-Block

    def test_thinking_accumulates_into_one_pinned_row(self):
        from window.feed_view import KIND_THINKING

        for piece in ("denke ", "kurz ", "nach"):
            self.page.on_event({"kind": "thinking_delta", "text": piece})
        self.assertEqual(self.kinds(), [KIND_THINKING])
        self.page.on_event({"kind": "assistant_delta", "text": "Hier die Antwort."})
        self.page.on_event({"kind": "done"})
        self.pump()
        row = self.view.rows()[0]
        self.assertEqual(row.payload["text"], "denke kurz nach")
        self.assertTrue(row.payload["finished"])
        self.assertFalse(self.view.is_pinned(0), "Denk-Block bleibt nach Ende gepinnt")

    # ------------------------------------------------------------- Streaming

    def test_stream_tokens_update_the_same_row(self):
        from window.app import Bubble
        from window.feed_view import KIND_BUBBLE

        for piece in ("Ein ", "zweiter ", "dritter "):
            self.page.on_event({"kind": "assistant_delta", "text": piece})
        self.page.on_event({"kind": "assistant", "text": "Ein zweiter dritter ", "streamed": True})
        self.page.on_event({"kind": "done"})
        self.pump()
        self.assertEqual(self.kinds(), [KIND_BUBBLE])
        row = self.view.rows()[0]
        self.assertEqual(row.payload["text"], "Ein zweiter dritter ")
        widget = self.view.widget_for(0)
        self.assertIsInstance(widget, Bubble)
        self.assertEqual(widget.plain_text(), "Ein zweiter dritter ")
        self.assertFalse(self.view.is_pinned(0))

    def test_an_empty_stream_bubble_never_stays(self):
        """Tool-only-Runden bauen eine Blase, die nie Text bekommt."""
        self.page.on_event({"kind": "assistant_start"})
        self.page.on_event({"kind": "tool", "name": "read_file", "args": {"p": "/"}})
        self.page.on_event({"kind": "tool_result", "text": "inhalt"})
        self.page.on_event({"kind": "done"})
        self.pump()
        self.assertNotIn("bubble", self.kinds())
        self.assertEqual(self.kinds(), ["tool"])
        self.assertEqual(self.view.rows()[0].payload["result"], "inhalt")

    def test_a_tool_trace_goes_live_and_settles(self):
        from widgets.pages import ToolTraceWidget
        from window.feed_view import KIND_TOOL

        self.page.on_event({"kind": "tool", "name": "read_file", "args": {"p": "/"}})
        self.page.on_event({"kind": "tool_result", "text": "dateiinhalt"})
        self.pump()
        self.assertEqual(self.kinds(), [KIND_TOOL])
        widget = self.view.widget_for(0)
        self.assertIsInstance(widget, ToolTraceWidget)
        self.assertIn("dateiinhalt", widget._payload())
        self.assertFalse(self.view.is_pinned(0), "erledigter Trace muss recycelbar sein")

    def test_expanding_a_block_grows_its_row(self):
        """Aufklappen muss die Zeile wachsen — sonst läuft der Text aus ihr.

        Der virtuelle Feed setzt die Zeilenhöhe selbst. Gemessen blieb eine
        aufgeklappte Denk-Zeile bei 36 px, obwohl ihr Text 146 px brauchte.
        """
        from widgets.pages import ToolTraceWidget

        self.page.on_event({"kind": "thinking_delta", "text": "denke kurz nach"})
        self.page.on_event({"kind": "tool", "name": "read_file", "args": {"p": "/"}})
        self.page.on_event({"kind": "tool_result", "text": "x" * 4000})
        self.page.on_event({"kind": "done"})
        self.pump()

        think = self.view.widget_for(0)
        think._toggle.setChecked(True)
        self.pump()
        row = self.view.rows()[0]
        self.assertGreater(row.height, 60, f"Denk-Zeile blieb auf {row.height} px")
        self.assertGreaterEqual(row.height, think.sizeHint().height())
        # Die Zeile darunter rutscht dadurch korrekt nach.
        self.assertGreater(self.view._y_of(1), row.height)

        trace: ToolTraceWidget = self.view.widget_for(1)
        trace._toggle.setChecked(True)
        self.pump()
        self.assertGreater(self.view.rows()[1].height, 60)

    # ------------------------------------------------------------- Neustarts

    def test_a_new_session_clears_rows_and_pins(self):
        self.page.on_event({"kind": "assistant_delta", "text": "alt"})
        self.page.on_event({"kind": "done"})
        self.pump()
        self.assertEqual(self.view.row_count(), 1)
        self.page.on_new_session()
        self.pump()
        self.assertEqual(self.view.row_count(), 0)
        self.assertEqual(len(self.view._widgets), 0)
        self.assertEqual(self.view._pinned, set())
        self.assertEqual(self.page._stream_idx, None)
        self.assertEqual(self.page._ask_rows, {})

    # --------------------------------------------------------- Arbeitsgaenge

    def test_a_long_turn_collapses_into_one_step_group(self):
        """Owner (2027-01-01): „nach einem prompt vieles liest, denkt etc."

        Laufen bleibt der Arbeitsgang sichtbar; fertig gedreht wird er eine
        Zeile. Zwei Schritte bleiben dagegen zwei Zeilen — die muss niemand
        erst aufklappen.
        """
        from window.feed_view import KIND_GROUP

        for i in range(3):
            self.page.on_event({"kind": "tool", "name": f"read_file_{i}", "args": {}})
            self.page.on_event({"kind": "tool_result", "text": "inhalt"})
        self.page.on_event({"kind": "assistant_delta", "text": "Ergebnis."})
        self.page.on_event({"kind": "done"})
        self.pump()
        kinds = self.kinds()
        self.assertEqual(kinds.count(KIND_GROUP), 1, f"{kinds} — kein Arbeitsgang")
        self.assertEqual(kinds[-1], "bubble", "die Antwort muss dahinterstehen")

        self.page.on_event({"kind": "tool", "name": "ls", "args": {}})
        self.page.on_event({"kind": "tool_result", "text": "x"})
        self.page.on_event({"kind": "assistant_delta", "text": "Noch eins."})
        self.page.on_event({"kind": "done"})
        self.pump()
        self.assertNotIn(KIND_GROUP, self.kinds()[1:],
                         "zwei Schritte wurden trotzdem zusammengefasst")

    def test_a_replayed_history_groups_the_same_way(self):
        from window.feed_view import KIND_GROUP

        self.page.session.messages = [
            {"role": "user", "content": "frage"},
            {"role": "assistant", "content": "", "thinking": "denke",
             "tool_calls": [{"id": "t1", "function": {"name": "read_file",
                                                      "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "t1", "name": "read_file",
             "content": "inhalt"},
            {"role": "assistant", "content": "", "thinking": "weiter gedacht"},
            {"role": "tool", "tool_call_id": "t2", "name": "ls", "content": "x"},
            {"role": "assistant", "content": "antwort"},
        ]
        self.page._replay_history_bubbles()
        self.pump()
        kinds = self.kinds()
        self.assertEqual(kinds.count(KIND_GROUP), 1, f"{kinds}")
        self.assertEqual(kinds[-1], "bubble")

    def test_expanding_a_group_builds_its_steps(self):
        from widgets.pages import StepGroupWidget

        self.page.session.messages = [
            {"role": "user", "content": "frage"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "function": {"name": "read_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "t1", "name": "read_file", "content": "a"},
            {"role": "tool", "tool_call_id": "t2", "name": "ls", "content": "b"},
            {"role": "tool", "tool_call_id": "t3", "name": "pwd", "content": "c"},
            {"role": "assistant", "content": "antwort"},
        ]
        self.page._replay_history_bubbles()
        self.pump()
        idx = self.kinds().index("group")
        group = self.view.widget_for(idx)
        self.assertIsInstance(group, StepGroupWidget)
        self.assertFalse(group._body_host.isVisible())

        group._toggle.setChecked(True)
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertEqual(group._built, 3, "nicht alle Schritte gebaut")
        self.assertEqual(group._body.count(), 3)
        self.assertGreater(group.sizeHint().height(), 60,
                           "aufgeklappt blieb die Zeile auf Kopfzeilen-Hoehe")

    # ------------------------------------------------- lebende Qwen-Session

    def _fake_qwen_session(self, session_id: str = "q1"):
        """Eine qwen-Projektstruktur mit Denken, Tool und Antwort.

        qwen trägt den Gedankengang im ``text`` und kennzeichnet ihn mit
        ``thought: true`` — gemessen an einer echten Session.
        """
        import json

        from harness.transcript import qwen as qwen_mod

        chats = self._tmp_dir / "qwen" / "projects" / "-tmp-probe" / "chats"
        chats.mkdir(parents=True)
        records = [
            {"type": "user", "cwd": "/tmp/projekt",
             "message": {"parts": [{"text": "frage eins"}]}},
            {"type": "assistant", "cwd": "/tmp/projekt",
             "message": {"parts": [{"text": "denke", "thought": True},
                                   {"text": "antwort"}]}},
            {"type": "assistant", "cwd": "/tmp/projekt",
             "message": {"parts": [{"functionCall": {"id": "c1", "name": "ls",
                                                     "args": {}}},
                                   {"text": "weiter", "thought": True}]}},
            {"type": "tool_result", "cwd": "/tmp/projekt",
             "message": {"parts": [{"functionResponse": {
                 "id": "c1", "name": "ls", "response": {"output": "inhalt"}}}]}},
        ]
        (chats / f"{session_id}.jsonl").write_text(
            "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
        )
        (chats / f"{session_id}.cwd.json").write_text(
            json.dumps({"cwd": "/tmp/projekt"}), encoding="utf-8"
        )
        self.addCleanup(
            setattr, qwen_mod, "QWEN_CHATS", chats.parent.parent
        )
        qwen_mod.QWEN_CHATS = chats.parent.parent
        return qwen_mod

    def test_a_live_qwen_session_is_read_from_the_source(self):
        """Owner (2027-01-02): „live lesen".

        Die Kopie im Assistant-Store ist eine Momentaufnahme und altert still —
        gemessen stand in einer importierten Session kein Denken mehr, obwohl
        dieselbe Qwen-Datei 1 499 Denk-Parts trug.
        """
        self._fake_qwen_session()
        self.assertTrue(
            self.page._open_live_session("q1"), "lebende Session nicht geladen"
        )
        self.assertEqual(self.page._live_qwen, ("q1", "/tmp/projekt"))
        kinds = self.kinds()
        self.assertIn("thinking", kinds, "Denken fehlt im lebenden Transcript")
        self.assertIn("tool", kinds, "Tool-Spur fehlt im lebenden Transcript")
        self.assertTrue(self.page.session.read_only)

    def test_a_live_qwen_session_is_never_written_to_the_store(self):
        """NCC schreibt das fremde Transcript nicht — qwen schreibt es weiter."""
        self._fake_qwen_session()
        self.page._open_live_session("q1")

        self.page.session.persist()
        self.page.on_event({"kind": "done"})
        sessions = self._tmp_dir / "ncc-assistant" / "sessions"
        stored = list(sessions.glob("*.json")) if sessions.exists() else []
        self.assertEqual(stored, [], f"NCC hat geschrieben: {[p.name for p in stored]}")

    def test_sending_in_a_live_session_goes_to_the_harness(self):
        """Weiterschreiben heißt ``qwen --resume`` — nicht die eigene ChatSession."""
        import window.app as app_mod
        from PySide6.QtCore import QThread, Signal

        self._fake_qwen_session()
        self.page._open_live_session("q1")

        started: list[tuple] = []
        original = app_mod.QwenResumeWorker

        class _Stop(QThread):
            event = Signal(object)
            failed = Signal(str)

            def __init__(self, text, session_id, cwd, parent=None):
                super().__init__(parent)
                started.append((text, session_id, cwd))

            def run(self):
                return

        app_mod.QwenResumeWorker = _Stop
        try:
            self.page.composer.setPlainText("weiter")
            self.page.on_send()
            self.pump()
        finally:
            app_mod.QwenResumeWorker = original
        self.assertEqual(started, [("weiter", "q1", "/tmp/projekt")],
                         "der Turn ging nicht an qwen --resume")

    def test_the_qwen_tab_lists_the_live_sessions(self):
        """Die Liste zeigt den Stand bei qwen, nicht den einer alten Kopie."""
        self._fake_qwen_session()
        self.page.sidebar.show_source("qwen")
        entries = self.page.sidebar._entries()
        self.assertEqual([e["id"] for e in entries], ["q1"])
        self.assertTrue(entries[0]["live"])
        self.assertEqual(entries[0]["cwd"], "/tmp/projekt")

    # ------------------------------------------------- Follow-up-Vorschläge

    def test_a_finished_turn_offers_chips_that_fill_the_composer(self):
        """Owner (2027-01-02): „erst in den Composer füllen".

        Ein Klick auf den Chip sendet nichts — er füllt den Composer, und
        senden bleibt Nutzerentscheidung.
        """
        import window.app as app_mod
        from PySide6.QtCore import QThread, Signal
        from PySide6.QtWidgets import QPushButton

        self._fake_qwen_session()
        self.page._open_live_session("q1")

        original = app_mod.FollowupWorker

        class _Fake(QThread):
            finished_ok = Signal(list)

            def __init__(self, settings, messages, count, parent=None):
                super().__init__(parent)

            def run(self):
                self.finished_ok.emit(["run the tests now", "show me the diff"])

        app_mod.FollowupWorker = _Fake
        try:
            self.page._maybe_followups()
            self.pump()
        finally:
            app_mod.FollowupWorker = original

        bar = self.page.followup_bar
        self.assertFalse(bar.isHidden(), "keine Chips nach dem Turn")
        chips = bar.findChildren(QPushButton)
        self.assertEqual(len(chips), 2)
        chips[0].click()
        self.assertEqual(self.page.composer.toPlainText(), "run the tests now")

    def test_the_followup_parser_drops_lists_markdown_and_commands(self):
        """Qualitätsfilter nach qwenFollowup-Vorbild — ein Klick darf nichts auslösen."""
        from window.app import _parse_followups

        out = _parse_followups(
            "- **run** the tests now\n"
            "1. /commit the change\n"
            "looks good thanks\n"
            "show me the diff\n",
            3,
        )
        self.assertEqual(out, ["show me the diff"])

    def test_disabling_followups_keeps_the_bar_silent(self):
        from core.store.preferences import set_followup_suggestions

        self._fake_qwen_session()
        self.page._open_live_session("q1")
        set_followup_suggestions(False)

        self.page._maybe_followups()
        self.pump()
        self.assertIsNone(
            self.page._followup_worker, "Worker startete trotz ausgeschalteter Option"
        )
        self.assertTrue(self.page.followup_bar.isHidden())

    def test_the_settings_followup_controls_persist(self):
        from core.store.preferences import (
            get_followup_count,
            get_followup_suggestions,
        )
        from widgets.pages import SettingsPage

        page = SettingsPage()
        self.addCleanup(page.deleteLater)
        page.followup_count_spin.setValue(3)
        self.assertEqual(get_followup_count(), 3, "Anzahl nicht gespeichert")
        page.followup_check.setChecked(False)
        self.assertFalse(get_followup_suggestions(), "Schalter nicht gespeichert")

    # ------------------------------------------------- Harness qwen im Chat

    def _patch_qwen_worker(self):
        import window.app as app_mod
        from PySide6.QtCore import QThread, Signal

        started: list[tuple] = []
        original = app_mod.ChatQwenWorker

        class _Stop(QThread):
            event = Signal(object)
            failed = Signal(str)

            def __init__(self, text, cwd, approval, resume, history, parent=None):
                super().__init__(parent)
                started.append((text, cwd, approval, resume))

            def run(self):
                return

        app_mod.ChatQwenWorker = _Stop
        self.addCleanup(setattr, app_mod, "ChatQwenWorker", original)
        return started

    def test_qwen_harness_chat_goes_over_the_harness(self):
        """Owner (2027-01-02): Harness qwen fährt den Turn über Qwen-Code-Tools."""
        from core.store.preferences import get_chat_approval_mode

        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("qwen")
        )
        started = self._patch_qwen_worker()
        self.page.composer.setPlainText("commit das")
        self.page.on_send()
        self.pump()

        self.assertEqual(len(started), 1, "Turn ging nicht an den qwen-Harness")
        text, _cwd, approval, resume = started[0]
        self.assertEqual(text, "commit das")
        self.assertEqual(approval, get_chat_approval_mode())
        self.assertEqual(resume, None, "frische Kette startet ohne resume")
        self.assertEqual(
            self.page.session.messages[-1]["content"], "commit das",
            "Nutzer-Nachricht fehlt im NCC-Chat",
        )

    def test_the_qwen_chain_resumes_the_same_session(self):
        started = self._patch_qwen_worker()
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("qwen")
        )
        self.page.on_event({"kind": "qwen_session", "session_id": "qs-1"})
        self.assertEqual(self.page.session.qwen_session_id, "qs-1")
        self.page.composer.setPlainText("und jetzt pushen")
        self.page.on_send()
        self.pump()
        self.assertEqual(started[-1][3], "qs-1", "zweite Runde ohne resume")

    def test_native_harness_stays_control_plane(self):
        """Owner: nur Harness native bleibt das Control-Plane-Assistent."""
        import window.app as app_mod
        from PySide6.QtCore import QThread, Signal

        original = app_mod.ChatWorker
        started: list[str] = []

        class _Stop(QThread):
            event = Signal(object)
            failed = Signal(str)

            def __init__(self, session, text="", images=None, parent=None,
                         compact=False):
                super().__init__(parent)
                started.append(text)

            def run(self):
                return

        app_mod.ChatWorker = _Stop
        self.addCleanup(setattr, app_mod, "ChatWorker", original)
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("native")
        )
        self.page.composer.setPlainText("hi")
        self.page.on_send()
        self.pump()
        self.assertEqual(started, ["hi"], "native-Turn lief nicht über ChatSession")

    def test_the_approval_combo_persists_and_gates_on_qwen(self):
        from core.store.preferences import get_chat_approval_mode

        self.page.approval_combo.setCurrentIndex(
            self.page.approval_combo.findData("auto")
        )
        self.assertEqual(get_chat_approval_mode(), "auto", "Modus nicht gespeichert")
        self.assertFalse(
            self.page.approval_combo.isEnabled(),
            "bei native darf der Modus nicht aktiv sein",
        )
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("qwen")
        )
        self.assertTrue(self.page.approval_combo.isEnabled())

    # ------------------------------------------- Arbeitsordner pro Chat

    def test_the_cwd_chip_sets_and_shows_the_chat_folder(self):
        """Owner (2027-01-02): der Chip zeigt den wirksamen Ordner und merkt ihn."""
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("qwen")
        )
        self.page._set_cwd("/tmp/projekt-a")
        self.assertEqual(self.page.session.qwen_cwd, "/tmp/projekt-a")
        self.assertEqual(
            self.page.cwd_btn.text(), "projekt-a",
            "der Chip zeigt nicht den wirksamen Ordner",
        )
        from core.store.preferences import get_qwen_cwd_history

        self.assertEqual(get_qwen_cwd_history()[0], "/tmp/projekt-a")

    def test_a_qwen_turn_runs_in_the_chat_folder(self):
        started = self._patch_qwen_worker()
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("qwen")
        )
        self.page._set_cwd("/tmp/projekt-b")
        self.page.composer.setPlainText("bau das")
        self.page.on_send()
        self.pump()
        self.assertEqual(
            started[-1][1], "/tmp/projekt-b",
            "der Turn lief nicht im Chat-Ordner",
        )

    def test_a_new_chat_forgets_the_previous_project_chain(self):
        """Regression: 'New' riss qwen-Kette und Ordner des alten Chats mit."""
        self.page.on_event({"kind": "qwen_session", "session_id": "qs-alt"})
        self.page._set_cwd("/tmp/projekt-alt")
        self.page.on_new_session()
        self.assertEqual(self.page.session.qwen_session_id, "")
        self.assertEqual(self.page.session.qwen_cwd, "")
        self.assertEqual(
            self.page.cwd_btn.text(), "projekt-alt",
            "ein frischer Chat soll den letzten Ordner erben",
        )

    def test_a_new_chat_inherits_the_current_qwen_project_folder(self):
        """Owner (2027-01-02): frischer Chat übernimmt den Ordner, in dem
        gerade mit qwen Code gearbeitet wird — nicht Home."""
        self.page._ambient_cwd = lambda: "/tmp/ambient-projekt"
        self.assertEqual(
            self.page._effective_cwd(), "/tmp/ambient-projekt",
            "neuer Chat ohne eigenen Ordner lief nicht im Qwen-Projekt",
        )
        self.page._refresh_cwd_label()
        self.assertEqual(self.page.cwd_btn.text(), "ambient-projekt")

    def test_the_folder_chip_is_gated_like_the_approval_combo(self):
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("native")
        )
        self.assertFalse(self.page.cwd_btn.isEnabled())
        self.page.harness_combo.setCurrentIndex(
            self.page.harness_combo.findData("qwen")
        )
        self.assertTrue(self.page.cwd_btn.isEnabled())

    def test_the_settings_scroll_speed_reaches_the_chat_feed(self):
        """Die Einstellung sitzt in den Settings — wirken muss sie im Feed."""
        from widgets.pages import SettingsPage

        from core.store.preferences import get_scroll_step

        page = SettingsPage()
        self.addCleanup(page.deleteLater)
        page.chat_prefs_changed.connect(self.page.apply_scroll_prefs)

        page.scroll_step_spin.setValue(400)
        self.assertEqual(get_scroll_step(), 400, "die Einstellung wurde nicht gespeichert")
        self.assertEqual(self.page.feed_view.scroll_step(), 400,
                         "der Feed uebernah die Geschwindigkeit nicht")

    def test_opening_a_session_lands_at_the_latest_message(self):
        """Regression: ein geklickter Chat landete oben im Transcript.

        ``_load_session_id`` leert den Feed und spielt den Verlauf ab — der
        Sprung nach unten fehlte. Bei Tausenden Zeilen heißt das: der Nutzer
        landet mitten in der Geschichte, ohne ihn darum gebeten zu haben.
        """
        import window.app as app_mod

        original = app_mod.load_session
        messages = [
            {"role": "user" if i % 2 == 0 else "assistant",
             "content": f"Nr. {i} " + "wort " * 30}
            for i in range(80)
        ]
        app_mod.load_session = lambda _sid: {
            "id": "s-1",
            "title": "alt",
            "model": None,
            "source": "qwen",
            "messages": messages,
        }
        try:
            self.page._load_session_id("s-1")
            self.pump(10)
            bar = self.view.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0, "Transcript hat keine Höhe")
            self.assertEqual(bar.value(), bar.maximum(),
                             "geöffnetes Chat landet nicht bei der letzten Nachricht")
        finally:
            app_mod.load_session = original

    def test_a_reloaded_history_has_no_live_pins(self):
        self.page.session.messages = [
            {"role": "user", "content": "frage"},
            {"role": "assistant", "content": "antwort"},
        ]
        self.page.on_event({"kind": "assistant_delta", "text": "live"})
        self.page._replay_history_bubbles()
        self.pump()
        self.assertEqual(self.kinds(), ["bubble", "bubble"])
        self.assertEqual(self.view._pinned, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)