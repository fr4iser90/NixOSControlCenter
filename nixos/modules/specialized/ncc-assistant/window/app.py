"""Qt6 multi-tab window for NCC AI (Plasma-friendly)."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import sys
import threading
import traceback
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import (
    QFont,
    QGuiApplication,
    QIcon,
    QKeyEvent,
    QPalette,
    QPixmap,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.policy.auth import apply_api_key, with_cached_credentials
from core.store.config import Settings
from window.feed_view import (
    GROUP_MIN_ROWS,
    FeedRow,
    FeedView,
    KIND_ASK,
    KIND_BUBBLE,
    KIND_GROUP,
    KIND_THINKING,
    KIND_TOOL,
    _PLACEHOLDER_CHARS,
)
from core.runtime.history import (
    SOURCE_LABELS,
    SOURCE_NCC,
    SOURCE_QWEN,
    delete_session,
    list_sessions,
    load_session,
    session_plaintext,
)
from core.store.preferences import (
    apply_startup_preferences,
    set_last_model,
    set_last_provider,
)
from core.store.providers import (
    apply_provider_settings,
    ensure_seeded,
    find_provider_by_endpoint,
    get_provider,
)
from widgets.providers import edit_provider_dialog
from core.runtime.runtime import ToolRuntime
from core.runtime.session import ChatSession
from core.render.transcript import (
    format_from_index_plaintext,
    format_messages_markdown,
    format_messages_plaintext,
    message_plaintext,
)

try:
    from ncc_gui.dialogs import confirm as gui_engine_confirm
except ImportError:  # pragma: no cover
    gui_engine_confirm = None

MAX_IMAGE_BYTES = 8 * 1024 * 1024

#: How long closing the window waits for a worker it owns. A QThread destroyed mid-run is fatal in
#: Qt, so the wait is what turns "quit during a fetch" from a SIGABRT into a closed window; the
#: bound is what keeps a wedged gateway from holding the close forever.
THREAD_STOP_WAIT_MS = 2000


class ConfirmBridge(QObject):
    """Ask the GUI thread for write/rebuild confirmation from a worker thread."""

    ask = Signal(dict)

    def __init__(self) -> None:
        super().__init__()
        self._event = threading.Event()
        self._answer = False

    def confirm(self, payload: dict) -> bool:
        self._event.clear()
        self._answer = False
        self.ask.emit(payload)
        self._event.wait(timeout=600)
        return self._answer

    @Slot(bool)
    def resolve(self, ok: bool) -> None:
        self._answer = ok
        self._event.set()


class AuthDialog(QDialog):
    def __init__(self, endpoint: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        host = urlparse(endpoint).netloc or endpoint
        self.setWindowTitle("NCC AI - API key")
        self.setModal(True)
        self.resize(440, 200)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                f"Authentication required for <b>{host}</b>.<br/>"
                "Stored in ~/.config/ncc-assistant/ - never in systemConfig."
            )
        )
        form = QFormLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("API key", self.key_edit)
        self.header_combo = QComboBox()
        self.header_combo.addItem("Auto-detect", "auto")
        self.header_combo.addItem("X-API-KEY", "X-API-KEY")
        self.header_combo.addItem("x-api-key", "x-api-key")
        self.header_combo.addItem("x-ai-key", "x-ai-key")
        self.header_combo.addItem("Authorization (Bearer)", "Authorization")
        self.header_combo.addItem("Custom…", "custom")
        self.header_combo.currentIndexChanged.connect(self._on_header_mode)
        form.addRow("Header", self.header_combo)
        self.header_custom = QLineEdit()
        self.header_custom.setPlaceholderText("Custom header name")
        self.header_custom.hide()
        form.addRow("", self.header_custom)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.key_edit.setFocus()

    def _on_header_mode(self, _index: int = 0) -> None:
        self.header_custom.setVisible(self.header_combo.currentData() == "custom")

    def values(self) -> tuple[str, str | None]:
        key = self.key_edit.text()
        mode = self.header_combo.currentData()
        if mode == "auto":
            return key, None
        if mode == "custom":
            custom = self.header_custom.text().strip()
            return key, custom or None
        return key, str(mode)


def prompt_auth_dialog(
    settings: Settings, parent: QWidget | None = None
) -> Settings:
    dlg = AuthDialog(settings.endpoint, parent)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        raise RuntimeError("Authentication cancelled.")
    key, header = dlg.values()
    if header is None:
        return apply_api_key(settings, key)
    return apply_api_key(settings, key, preferred_header=header)


class SessionPicker(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("NCC AI - Sessions")
        self.resize(520, 420)
        self.choice: str | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Continue a previous chat or start a new one."))
        self.list = QListWidget()
        for s in list_sessions():
            item = QListWidgetItem(
                f"{s['title']}\n{s['updated'][:19]}  |  {s.get('model') or ''}  |  {s['message_count']} msgs"
            )
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(self._continue_item)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        new_btn = QPushButton("New chat")
        new_btn.clicked.connect(self._new)
        cont_btn = QPushButton("Continue")
        cont_btn.clicked.connect(self._continue)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(new_btn)
        row.addWidget(cont_btn)
        row.addWidget(cancel)
        layout.addLayout(row)

    def _new(self) -> None:
        self.choice = "new"
        self.accept()

    def _continue(self) -> None:
        item = self.list.currentItem()
        if not item:
            if self.list.count() == 0:
                self._new()
                return
            QMessageBox.information(self, "NCC AI", "Select a session first.")
            return
        self.choice = item.data(Qt.ItemDataRole.UserRole)
        self.accept()

    def _continue_item(self, item: QListWidgetItem) -> None:
        self.choice = item.data(Qt.ItemDataRole.UserRole)
        self.accept()


class SessionRow(QWidget):
    """Three-line history row: title / model·provider / date·msgs + icon actions."""

    open_clicked = Signal(str)
    delete_clicked = Signal(str)
    copy_clicked = Signal(str)

    def __init__(self, meta: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session_id = str(meta.get("id") or "")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 4, 6)
        lay.setSpacing(4)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)

        raw_title = str(meta.get("title") or "Untitled").replace("\n", " ").strip()
        title = QLabel(raw_title)
        title.setObjectName("nccSessionTitle")
        title.setStyleSheet(
            "QLabel#nccSessionTitle { font-weight: 700; color: palette(window-text); }"
        )
        title.setWordWrap(False)
        title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title.setToolTip(raw_title)
        # Elide long titles (fixed sidebar width)
        title.setText(
            title.fontMetrics().elidedText(raw_title, Qt.TextElideMode.ElideRight, 180)
        )
        title.setCursor(Qt.CursorShape.PointingHandCursor)
        title.mousePressEvent = lambda _e: self.open_clicked.emit(self.session_id)  # type: ignore[method-assign]
        text_col.addWidget(title)

        model = str(meta.get("model") or "—")
        provider = str(meta.get("provider") or "").strip()
        if not provider:
            ep = str(meta.get("endpoint") or "")
            provider = ep.split("//")[-1].split("/")[0] if ep else "—"
        src = str(meta.get("source") or SOURCE_NCC)
        if meta.get("live"):
            # Lebende Qwen-Session: gelesen wird bei jedem Klick frisch, deshalb
            # zählt der Stand jetzt — nicht der einer alten Kopie.
            line2_text = f"{SOURCE_LABELS.get(src, src)}  ·  live"
        elif src != SOURCE_NCC:
            # Imported chat: the source is the useful "model" line, not "—".
            line2_text = f"{SOURCE_LABELS.get(src, src)}  ·  Kopie"
        else:
            line2_text = f"{model}  ·  {provider}"
        line2 = QLabel(
            title.fontMetrics().elidedText(line2_text, Qt.TextElideMode.ElideRight, 180)
        )
        line2.setObjectName("nccSessionMeta")
        line2.setStyleSheet(
            "QLabel#nccSessionMeta { color: palette(window-text); font-size: 11px; }"
        )
        line2.setWordWrap(False)
        line2.setToolTip(line2_text)
        line2.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line2.setCursor(Qt.CursorShape.PointingHandCursor)
        line2.mousePressEvent = lambda _e: self.open_clicked.emit(self.session_id)  # type: ignore[method-assign]
        text_col.addWidget(line2)

        updated = (meta.get("updated") or "")[:16].replace("T", " ")
        count = int(meta.get("message_count") or 0)
        if meta.get("live"):
            # Eine lebende Session hat keine Nachrichtenzahl, die man ohne
            # Datei-Lesung hätte — dafür steht hier, in welchem Projekt sie lief.
            project = Path(str(meta.get("cwd") or "")).name
            line3 = QLabel(f"{updated}  ·  {project}" if project else updated)
        else:
            line3 = QLabel(f"{updated}  ·  {count} msgs")
        line3.setObjectName("nccSessionDate")
        line3.setStyleSheet(
            "QLabel#nccSessionDate { color: palette(placeholder-text); font-size: 11px; }"
        )
        line3.setWordWrap(False)
        line3.setCursor(Qt.CursorShape.PointingHandCursor)
        line3.mousePressEvent = lambda _e: self.open_clicked.emit(self.session_id)  # type: ignore[method-assign]
        text_col.addWidget(line3)

        lay.addLayout(text_col, stretch=1)

        actions = QVBoxLayout()
        actions.setSpacing(2)

        def _icon_btn(theme: str, tip: str, fallback: str) -> QToolButton:
            btn = QToolButton()
            btn.setAutoRaise(True)
            btn.setToolTip(tip)
            icon = QIcon.fromTheme(theme)
            if not icon.isNull():
                btn.setIcon(icon)
            else:
                btn.setText(fallback)
            return btn

        copy_btn = _icon_btn("edit-copy", "Copy transcript", "⎘")
        self._copy_btn = copy_btn
        copy_btn.clicked.connect(self._on_copy_clicked)
        actions.addWidget(copy_btn)

        if not meta.get("live"):
            # Eine lebende Session gehört qwen — hier gäbe es nur etwas zu
            # löschen, das NCC nicht geschrieben hat.
            del_btn = _icon_btn("edit-delete", "Delete session", "⌫")
            del_btn.clicked.connect(lambda: self.delete_clicked.emit(self.session_id))
            actions.addWidget(del_btn)
        actions.addStretch()
        lay.addLayout(actions)

    def _on_copy_clicked(self) -> None:
        self.copy_clicked.emit(self.session_id)
        btn = self._copy_btn
        prev_tip = btn.toolTip()
        prev_text = btn.text()
        had_icon = not btn.icon().isNull()
        btn.setToolTip("Copied")
        ok = QIcon.fromTheme("dialog-ok")
        if not ok.isNull():
            btn.setIcon(ok)
            btn.setText("")
        else:
            btn.setIcon(QIcon())
            btn.setText("✓")

        def _restore() -> None:
            btn.setToolTip(prev_tip or "Copy transcript")
            if had_icon:
                icon = QIcon.fromTheme("edit-copy")
                btn.setText("")
                if not icon.isNull():
                    btn.setIcon(icon)
                else:
                    btn.setText(prev_text or "⎘")
            else:
                btn.setIcon(QIcon())
                btn.setText(prev_text or "⎘")

        QTimer.singleShot(1200, _restore)


class SessionSidebar(QWidget):
    """Persistent chat history list (left of the chat feed)."""

    session_selected = Signal(str)
    new_requested = Signal()
    import_requested = Signal()
    session_deleted = Signal(str)
    source_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("nccSessionSidebar")
        self.setFixedWidth(260)
        self.source = SOURCE_NCC
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel("History")
        title.setStyleSheet("font-weight: 700; color: palette(window-text);")
        head.addWidget(title)
        head.addStretch()
        import_btn = QPushButton("+")
        import_btn.setToolTip("Qwen-Session importieren — Verlauf aus Qwen Code übernehmen")
        import_btn.clicked.connect(self.import_requested.emit)
        head.addWidget(import_btn)
        new_btn = QPushButton("New")
        new_btn.setToolTip("Start a new chat session")
        new_btn.clicked.connect(self.new_requested.emit)
        head.addWidget(new_btn)
        lay.addLayout(head)

        # Owner (2027-01-01): eigene Chats und importierte fremde Sessions
        # strikt getrennt — ein Verwechseln darf nicht möglich sein.
        src_row = QHBoxLayout()
        src_row.setSpacing(4)
        self._source_btns: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for src in (SOURCE_NCC, SOURCE_QWEN):
            btn = QPushButton(SOURCE_LABELS.get(src, src))
            btn.setObjectName("nccSourceTab")
            btn.setCheckable(True)
            btn.setToolTip(
                "Eigene Assistant-Chats"
                if src == SOURCE_NCC
                else "Aus Qwen Code importierte Sessions"
            )
            btn.clicked.connect(lambda _checked=False, s=src: self._set_source(s))
            group.addButton(btn)
            src_row.addWidget(btn)
            self._source_btns[src] = btn
        src_row.addStretch()
        lay.addLayout(src_row)
        self._source_btns[SOURCE_NCC].setChecked(True)

        self.list = QListWidget()
        self.list.setObjectName("nccSessionList")
        self.list.setSpacing(4)
        self.list.setStyleSheet(
            "QListWidget#nccSessionList {"
            "  border: none; background: transparent;"
            "}"
            "QListWidget#nccSessionList::item {"
            "  border: 1px solid palette(mid); border-radius: 8px;"
            "  background: palette(base); margin: 0px;"
            "}"
            "QListWidget#nccSessionList::item:selected {"
            "  background: palette(highlight);"
            "}"
        )
        lay.addWidget(self.list, stretch=1)

        self._hint = QLabel()
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet("color: palette(placeholder-text); font-size: 11px;")
        lay.addWidget(self._hint)
        self._update_hint()

    def _update_hint(self) -> None:
        if self.source == SOURCE_QWEN:
            self._hint.setText(
                "Aus Qwen Code importiert — Qwen's eigene Dateien bleiben "
                "unverändert, neue Nachrichten landen nur hier."
            )
        else:
            self._hint.setText("Saved under ~/.config/ncc-assistant/sessions")

    def _set_source(self, source: str) -> None:
        if source == self.source:
            return
        self.source = source
        btn = self._source_btns.get(source)
        if btn is not None:
            btn.setChecked(True)
        self._update_hint()
        self.source_changed.emit(source)
        self.refresh()

    def show_source(self, source: str, current_id: str | None = None) -> None:
        """Jump to the tab that owns `current_id` (import, picker, New)."""
        btn = self._source_btns.get(source)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        if source == self.source:
            self.refresh(current_id)
            return
        self.source = source
        self._update_hint()
        self.source_changed.emit(source)
        self.refresh(current_id)

    def _entries(self) -> list[dict]:
        """Was diese Quelle lists — bei Qwen die lebenden Sessions zuerst.

        Owner (2027-01-02): „live lesen". Eine alte Kopie im Assistant-Store
        altert still (gemessen: 1 297 von 4 322 Nachrichten), deshalb steht die
        lebende Session vorn. Kopien bleiben dran, deren Qwen-Datei es nicht
        mehr gibt — sonst wäre der Verlauf weg.
        """
        if self.source != SOURCE_QWEN:
            return list_sessions(source=self.source)
        from harness.transcript import get

        adapter = get(SOURCE_QWEN)
        live: list[dict] = []
        if adapter is not None:
            try:
                live = adapter.list_sessions(limit=100)
            except Exception:  # noqa: BLE001 — eine kaputte Quelle darf die Liste nicht graben
                live = []
        seen = {str(item.get("id")) for item in live}
        rows: list[dict] = [
            {
                "id": str(item.get("id")),
                "source": SOURCE_QWEN,
                "title": item.get("title") or "Qwen",
                "updated": item.get("started") or "",
                "model": "",
                "message_count": 0,
                "cwd": str(item.get("cwd") or ""),
                "live": True,
            }
            for item in live
        ]
        for stored in list_sessions(source=SOURCE_QWEN):
            origin = str(stored.get("origin_id") or "")
            if origin and origin in seen:
                continue
            rows.append(stored)
        return rows

    def refresh(self, current_id: str | None = None) -> None:
        self.list.clear()
        for s in self._entries():
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            item.setSizeHint(QSize(240, 72))
            row = SessionRow(s)
            row.open_clicked.connect(self._on_open)
            row.delete_clicked.connect(self._on_delete)
            row.copy_clicked.connect(self._on_copy)
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
            if current_id and s["id"] == current_id:
                self.list.setCurrentItem(item)

    def _on_open(self, session_id: str) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == session_id:
                self.list.setCurrentItem(item)
                break
        self.session_selected.emit(session_id)

    def _on_delete(self, session_id: str) -> None:
        reply = QMessageBox.question(
            self,
            "Delete session",
            "Delete this chat from history?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if delete_session(session_id):
            self.session_deleted.emit(session_id)
            self.refresh()

    def _on_copy(self, session_id: str) -> None:
        text = session_plaintext(session_id)
        if not text:
            text = self._live_plaintext(session_id)
        if not text:
            return
        QGuiApplication.clipboard().setText(text)

    def _live_plaintext(self, session_id: str) -> str:
        """Klartext einer lebenden fremden Session — sie liegt nicht im Store."""
        from core.render.transcript import format_messages_plaintext
        from harness.transcript import get

        adapter = get(SOURCE_QWEN)
        if adapter is None:
            return ""
        try:
            messages = adapter.load(session_id)
        except Exception:  # noqa: BLE001
            return ""
        if not messages:
            return ""
        return format_messages_plaintext(
            messages, header=f"{session_id}\nsource=qwen"
        )


class ModelsFetchWorker(QThread):
    """Background GET /models so ChatPage open stays responsive."""

    finished_ok = Signal(object)  # list[dict]
    failed = Signal(str, bool)  # message, is_auth

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings

    def run(self) -> None:
        try:
            from core.runtime.llm import LLMError, list_models

            self.finished_ok.emit(list_models(self._settings))
        except LLMError as exc:
            self.failed.emit(str(exc), bool(exc.is_auth))
        except Exception as exc:  # noqa: BLE001
            from core.runtime.llm import is_auth_failure_message

            self.failed.emit(str(exc), is_auth_failure_message(str(exc)))


class ChatWorker(QThread):
    event = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        session: ChatSession,
        text: str = "",
        images: list[dict[str, str]] | None = None,
        parent=None,
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._text = text
        self._images = images or []
        self._compact = compact

    def run(self) -> None:
        try:
            events = (
                self._session.compact_now()
                if self._compact
                else self._session.send(
                    self._text, images=self._images, prompt_auth=None
                )
            )
            for ev in events:
                self.event.emit(ev)
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc()}")


class QwenResumeWorker(QThread):
    """Ein Turn in eine lebende Qwen-Session — qwen trägt die Geschichte bei.

        Der Harness bekommt ``--resume <id>`` und das ``cwd`` der Session: ohne
        den Ordner findet qwen die Session nicht (gemessen 2027-01-02, qwen
        0.30.6 antwortet „No saved session found with ID …" von jedem anderen
        Verzeichnis aus).
    """

    event = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        text: str,
        session_id: str,
        cwd: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._session_id = session_id
        self._cwd = cwd

    def run(self) -> None:
        try:
            from harness import get_harness

            for ev in get_harness("qwen").send(
                self._text, cwd=self._cwd or None, resume=self._session_id
            ):
                self.event.emit(ev)
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc()}")


class ChatQwenWorker(QThread):
    """Ein Chat-Turn über den qwen-Harness — qwen bringt seine Tools mit.

    Owner (2027-01-02): Harness qwen im Chat soll über Qwen-Code-Tools laufen
    (Shell, Edit …); nur Harness native bleibt das Control-Plane-Assistent.
    ``resume`` hält die Kette: die erste Antwort liefert qwen's session_id,
    die nächste dreht dieselbe Session weiter. Der Approval-Modus kommt aus
    der Toolbar des Chats — headless kann nicht fragen, der Modus entscheidet.
    """

    event = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        text: str,
        cwd: str,
        approval: str,
        resume: str | None,
        history: list[dict],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._cwd = cwd
        self._approval = approval
        self._resume = resume
        self._history = history

    def run(self) -> None:
        try:
            from harness import get_harness

            for ev in get_harness("qwen").send(
                self._text,
                cwd=self._cwd or None,
                approval_mode=self._approval,
                resume=self._resume,
                history=self._history,
            ):
                self.event.emit(ev)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{exc}\n{traceback.format_exc()}")


_FOLLOWUP_PROMPT = (
    "You close a coding-assistant conversation. Predict the messages the USER "
    "would naturally type next, most likely first.\n"
    "Rules: each suggestion is one sentence of 2-12 words, plain text without "
    "markdown, numbering or quotes. No praise or acknowledgements, no 'Let me' "
    "or 'I'll', no meta commentary, no error text. Never start with '/' or '!'.\n"
    "Output exactly one suggestion per line and nothing else."
)

# qwen wirft Bewusstseinsfloskeln und AI-Stimme heraus; dieselbe Regel reicht.
_FOLLOWUP_REJECT_PREFIXES = (
    "looks good",
    "thanks",
    "thank you",
    "nice",
    "great",
    "let me",
    "i'll",
    "i will",
    "suggestion:",
)


def _parse_followups(text: str, count: int) -> list[str]:
    """Eine Vorhersage pro Zeile — Qualitätsfilter nach qwenFollowup-Vorbild.

    2–12 Wörter, unter 100 Zeichen, kein Markdown, keine Zahl-Listen, keine
    Slash-/Shell-Befehle (ein Klick darf nichts auto-auslösen).
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        # Listen-Marker und Nummerierung ab: eine Vorhersage ist Prosa, keine Liste.
        line = re.sub(r"^([-*•]|\d+[.)])\s*", "", line).strip()
        line = line.strip("\"'` ")
        if not line or len(line) > 100:
            continue
        words = line.split()
        if not 2 <= len(words) <= 12:
            continue
        if any(ch in line for ch in "*`#>_|"):
            continue
        low = line.lower()
        if low.startswith(("/", "!")):
            continue
        if any(low.startswith(p) for p in _FOLLOWUP_REJECT_PREFIXES):
            continue
        if low in seen:
            continue
        seen.add(low)
        out.append(line)
        if len(out) >= max(1, count):
            break
    return out


class FollowupWorker(QThread):
    """Sagt die nächste Nutzer-Nachricht voraus — eigener kleiner LLM-Call.

    Qwen macht dasselbe nach einem sauber endenden Turn (seine Follow-up
    Suggestions); erzeugt wird das nur für eigene Clients, deshalb erzeugt
    der Assistant es selbst — für den nativen wie den qwen-Harness alike.
    Fehler bleiben still: eine fehlende Vorhersage ist keine Warnung wert.
    """

    finished_ok = Signal(list)

    def __init__(
        self,
        settings: Settings,
        messages: list[dict],
        count: int,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._messages = messages
        self._count = count

    def run(self) -> None:
        try:
            from core.runtime.llm import chat_completion

            messages = [{"role": "system", "content": _FOLLOWUP_PROMPT}, *self._messages]
            reply = chat_completion(self._settings, messages)
            self.finished_ok.emit(
                _parse_followups(str(reply.get("content") or ""), self._count)
            )
        except Exception:  # noqa: BLE001 — eine fehlgeschlagene Vorhersage bleibt leer
            return


class FollowupBar(QWidget):
    """Klickbare nächst-Nachrichten-Chips zwischen Feed und Composer.

    Owner (2027-01-02): ein Klick füllt den Composer — senden bleibt seine
    Entscheidung (wie qwen Tab-to-fill, nur per Klick).
    """

    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._lay = lay
        hint = QLabel("Weiter:")
        hint.setStyleSheet("color: palette(placeholder-text);")
        lay.addWidget(hint)
        lay.addStretch(1)
        self.hide()

    def set_suggestions(self, items: list[str]) -> None:
        self.clear()
        for text in items:
            btn = QPushButton(text)
            btn.setToolTip("Füllt den Composer mit diesem Vorschlag")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, t=text: self.picked.emit(t))
            self._lay.insertWidget(self._lay.count() - 1, btn)
        if items:
            self.show()

    def clear(self) -> None:
        while self._lay.count() > 2:
            item = self._lay.takeAt(self._lay.count() - 2)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.hide()


class ContextProbeWorker(QThread):
    """Reads the context meter off the UI thread — the window probe is HTTP."""

    finished_ok = Signal(object)

    def __init__(self, session: ChatSession, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._session = session
        # Guards against painting a reading for a session the user left mid-probe.
        self.session_id = session.session_id

    def run(self) -> None:
        try:
            self.finished_ok.emit(self._session.context_report())
        except Exception:  # noqa: BLE001 — a missing reading must not nag
            pass


from widgets.pages import (
    AgentPage,
    AskWidget,
    DiffReviewDialog,
    JobsPage,
    PluginsPage,
    SchedulesPage,
    SettingsPage,
    StepGroupWidget,
    ThinkingBlock,
    ToolTraceWidget,
    ToolsPage,
)
from widgets.templates import TemplatesPage


_PLAIN_MEASURE_DOC: QTextDocument | None = None


def _plain_measure_doc() -> QTextDocument:
    """Ein geteiltes Mess-Dokument — pro Blase eins kostet bei 5000 Zeilen."""
    global _PLAIN_MEASURE_DOC
    if _PLAIN_MEASURE_DOC is None:
        _PLAIN_MEASURE_DOC = QTextDocument()
    return _PLAIN_MEASURE_DOC


class Bubble(QFrame):
    """Chat bubble — shared chrome with ToolTraceWidget (radius/margins/border)."""

    _RADIUS = 8
    _MARGINS = (10, 8, 10, 8)
    _SPACING = 4

    def __init__(
        self,
        role: str,
        text: str = "",
        *,
        markdown: bool = False,
        pixmap: QPixmap | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("nccBubble")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._markdown = markdown
        self._raw = text
        self._role = role

        role_l = role.lower()
        # Same radius/border weight for every role; only fill/accent differs.
        if role_l == "you":
            self.setProperty("nccRole", "you")
            bg, border = "palette(alternate-base)", "palette(mid)"
        elif role_l in ("assistant", "status"):
            self.setProperty("nccRole", "assistant")
            bg, border = "palette(base)", "palette(mid)"
        elif role_l == "error":
            self.setProperty("nccRole", "error")
            bg, border = "palette(alternate-base)", "#c44"
        else:
            self.setProperty("nccRole", "meta")
            bg, border = "palette(alternate-base)", "palette(mid)"

        self.setStyleSheet(
            f"QFrame#nccBubble[nccRole='{self.property('nccRole')}'] {{"
            f"  background: {bg};"
            f"  border: 1px solid {border};"
            f"  border-radius: {self._RADIUS}px;"
            "}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*self._MARGINS)
        layout.setSpacing(self._SPACING)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)

        who = QLabel(role)
        who.setObjectName("nccBubbleRole")
        who.setStyleSheet(
            "QLabel#nccBubbleRole {"
            "  font-weight: 700; font-size: 12px;"
            "  color: palette(window-text); padding: 0; margin: 0;"
            "}"
        )
        header.addWidget(who)
        header.addStretch()

        copy_btn = QToolButton()
        copy_btn.setAutoRaise(True)
        copy_btn.setFixedSize(22, 22)
        copy_btn.setToolTip("Copy message")
        copy_btn.setStyleSheet(
            "QToolButton { border: none; padding: 0; margin: 0; }"
        )
        icon = QIcon.fromTheme("edit-copy")
        if not icon.isNull():
            copy_btn.setIcon(icon)
        else:
            copy_btn.setText("⎘")
        copy_btn.clicked.connect(self.copy_to_clipboard)
        self._copy_btn = copy_btn
        header.addWidget(copy_btn)
        layout.addLayout(header)

        if pixmap is not None and not pixmap.isNull():
            img = QLabel()
            img.setPixmap(
                pixmap.scaled(
                    320,
                    240,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            layout.addWidget(img)

        if markdown:
            self.body = QTextBrowser()
            self.body.setOpenExternalLinks(True)
            self.body.setFrameShape(QFrame.Shape.NoFrame)
            self.body.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            self.body.setStyleSheet(
                "QTextBrowser { background: transparent; color: palette(text);"
                " padding: 0; margin: 0; border: none; }"
            )
            self.body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.body.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard
                | Qt.TextInteractionFlag.LinksAccessibleByMouse
            )
            self.set_markdown(text)
            layout.addWidget(self.body)
        else:
            self.body = QLabel(text)
            self.body.setWordWrap(True)
            # QLabel zentriert senkrecht (Default 129 = Left|VCenter). Der alte
            # Feed gab der Bubble genau ihr sizeHint und damit keine Luft; der
            # virtuelle Feed setzt jede Zeile auf eine feste Höhe, und da
            # wanderte der Text sonst in die Mitte der Blase.
            self.body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.body.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum
            )
            self.body.setStyleSheet(
                "color: palette(window-text); padding: 0; margin: 0;"
            )
            self.body.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard
            )
            layout.addWidget(self.body)

    def _markdown_doc_css(self) -> str:
        pal = self.palette()
        fg = pal.color(QPalette.ColorRole.WindowText).name()
        code_bg = pal.color(QPalette.ColorRole.AlternateBase).name()
        return (
            f"body {{ color: {fg}; }}"
            f"code, pre {{ background-color: {code_bg}; color: {fg}; }}"
            f"a {{ color: {pal.color(QPalette.ColorRole.Link).name()}; }}"
        )

    def set_markdown(self, text: str) -> None:
        self._raw = text
        if not isinstance(self.body, QTextBrowser):
            return
        raw = text or ""
        self.body.document().setDefaultStyleSheet(self._markdown_doc_css())
        if not raw.strip():
            self.body.clear()
            self.body.setFixedHeight(1)
            return
        self.body.setMarkdown(raw)
        doc = self.body.document()
        # Viewport is often 0 before first layout → wrong wrap → huge empty height.
        width = self.body.viewport().width()
        if width < 80:
            width = max(self.width() - 48, 480)
        doc.setTextWidth(float(width))
        h = int(doc.size().height()) + 10
        # Short replies stay short; long replies grow (hard cap for safety).
        self.body.setFixedHeight(max(28, min(h, 12000)))

    def append_markdown(self, piece: str) -> None:
        self.set_markdown((self._raw or "") + piece)

    def _fit_plain_height(self) -> None:
        """Reine Textblase auf ihre echte Umbruchhoehe bringen.

        ``QLabel.sizeHint`` bleibt nach einem Breitenwechsel stehen und lässt
        damit zu viel Höhe übrig. Gerechnet wird über ein geteiltes
        ``QTextDocument`` — derselbe Weg, den die Markdown-Blase geht.
        """
        if self._markdown or not isinstance(self.body, QLabel):
            return
        text = self._raw or ""
        if not text.strip():
            self.body.setFixedHeight(1)
            return
        # Ein QLabel hat kein viewport(); massgeblich ist die Inhaltsspalte des
        # Rahmens (Margen links/rechts = 10 + 10).
        width = self.width() - 20
        if width < 80:
            width = 480
        doc = _plain_measure_doc()
        doc.setTextWidth(float(width))
        doc.setPlainText(text)
        self.body.setFixedHeight(max(20, int(doc.size().height()) + 4))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Die Höhe hängt an der Breite, und beim Bau ist die Viewportbreite noch
        # 0 — set_markdown fällt dann auf 480 zurück und rechnet für eine
        # schmalere Spalte, als es am Ende gibt. Bei Breitenwechsel nachlegen,
        # sonst bleibt unter jedem Block Luft.
        if abs(event.oldSize().width() - event.size().width()) > 8:
            if self._markdown:
                self.set_markdown(self._raw)
            else:
                self._fit_plain_height()

    def plain_text(self) -> str:
        if self._markdown:
            return self._raw or ""
        if isinstance(self.body, QLabel):
            return self.body.text()
        return self._raw or ""

    def copy_to_clipboard(self) -> None:
        QGuiApplication.clipboard().setText(self.plain_text())
        btn = getattr(self, "_copy_btn", None)
        if btn is None:
            return
        prev_tip = btn.toolTip()
        prev_text = btn.text()
        btn.setToolTip("Copied")
        if btn.icon().isNull():
            btn.setText("✓")
        else:
            ok = QIcon.fromTheme("dialog-ok")
            if not ok.isNull():
                btn.setIcon(ok)
            else:
                btn.setText("✓")
                btn.setIcon(QIcon())

        def _restore() -> None:
            btn.setToolTip(prev_tip or "Copy message")
            if prev_text:
                btn.setText(prev_text)
                btn.setIcon(QIcon())
            else:
                icon = QIcon.fromTheme("edit-copy")
                btn.setText("")
                if not icon.isNull():
                    btn.setIcon(icon)
                else:
                    btn.setText("⎘")

        QTimer.singleShot(1200, _restore)

    def set_message_index(self, index: int | None) -> None:
        self._message_index = index

    def message_index(self) -> int | None:
        return getattr(self, "_message_index", None)


class TranscriptView(QTextBrowser):
    """Document-like working view of the same ChatSession.messages (read-only)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("nccTranscript")
        self.setOpenExternalLinks(True)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(
            "QTextBrowser#nccTranscript {"
            "  background: palette(base); color: palette(text);"
            "  padding: 16px 20px; border: none;"
            "  selection-background-color: palette(highlight);"
            "  selection-color: palette(highlighted-text);"
            "}"
        )
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_menu)
        self._plain_cache = ""
        self._copy_all_cb = None
        self._copy_md_cb = None

    def set_copy_handlers(self, copy_all, copy_md) -> None:
        self._copy_all_cb = copy_all
        self._copy_md_cb = copy_md

    def rebuild(
        self,
        messages: list,
        *,
        title: str | None = None,
        streaming: bool = False,
    ) -> None:
        md = format_messages_markdown(
            list(messages or []),
            include_system=False,
            include_tools=True,
            title=title or "Conversation",
        )
        self._plain_cache = format_messages_plaintext(
            list(messages or []), include_system=False, include_tools=True
        )
        if streaming:
            md = (
                md.rstrip()
                + "\n\n---\n\n"
                + "_A reply is still streaming in the Chat view. "
                "This text updates when that turn finishes._\n"
            )
        elif not (messages or []):
            md = (
                "# Conversation\n\n"
                "_No messages yet. Send a message in Chat, or keep typing here "
                "in the composer below — this view stays open._\n"
            )
            self._plain_cache = ""
        self.document().setDefaultStyleSheet(self._doc_css())
        self.setMarkdown(md)

    def _doc_css(self) -> str:
        pal = self.palette()
        fg = pal.color(QPalette.ColorRole.WindowText).name()
        muted = pal.color(QPalette.ColorRole.PlaceholderText).name()
        code_bg = pal.color(QPalette.ColorRole.AlternateBase).name()
        return (
            f"body {{ color: {fg}; font-size: 14px; }}"
            f"h1 {{ font-size: 18px; font-weight: 700; margin: 0 0 16px 0; }}"
            f"h3 {{ font-size: 13px; font-weight: 700; margin: 18px 0 6px 0;"
            f" color: {muted}; text-transform: none; }}"
            f"p {{ margin: 0 0 8px 0; }}"
            f"code, pre {{ background-color: {code_bg}; color: {fg}; }}"
            f"pre {{ padding: 8px; border-radius: 6px; }}"
            f"a {{ color: {pal.color(QPalette.ColorRole.Link).name()}; }}"
            f"hr {{ border: none; border-top: 1px solid {muted}; margin: 16px 0; }}"
        )

    def _on_menu(self, pos) -> None:
        menu = QMenu(self)
        cursor = self.textCursor()
        if cursor.hasSelection():
            act = menu.addAction("Copy")
            act.triggered.connect(
                lambda: QGuiApplication.clipboard().setText(cursor.selectedText())
            )
            menu.addSeparator()
        if self._copy_all_cb:
            menu.addAction("Copy entire chat", self._copy_all_cb)
        if self._copy_md_cb:
            menu.addAction("Copy entire chat as Markdown", self._copy_md_cb)
        menu.exec(self.mapToGlobal(pos))


class Composer(QTextEdit):
    submit = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            self.submit.emit()
            return
        super().keyPressEvent(event)


#: Zeilen, an denen ein Arbeitsgang ends — danach beginnt der nächste.
_GROUP_BOUNDARIES = (KIND_BUBBLE, KIND_GROUP, KIND_ASK)


def _group_runs(rows: list[FeedRow]) -> list[FeedRow]:
    """Denk- und Tool-Zeilen eines Arbeitsgangs zu einer Zeile fassen.

    Owner (2027-01-01): „nach einem prompt vieles liest, denkt etc." Ein
    Arbeitsgang zwischen zwei Antworten kann Dutzend Zeilen haben. Ab
    ``GROUP_MIN_ROWS`` wird er eine zugeklappte Arbeitsgang-Zeile; darunter
    bleibt jede Zeile für sich — zwei Tool-Aufrufe lohnt es nicht, sie erst
    aufklappen zu lassen.
    """
    out: list[FeedRow] = []
    run: list[FeedRow] = []

    def flush() -> None:
        if not run:
            return
        if len(run) >= GROUP_MIN_ROWS:
            out.append(
                FeedRow(
                    KIND_GROUP,
                    {
                        "items": [
                            {"kind": row.kind, "payload": dict(row.payload)}
                            for row in run
                        ]
                    },
                )
            )
        else:
            out.extend(run)
        run.clear()

    for row in rows:
        if row.kind in (KIND_THINKING, KIND_TOOL):
            run.append(row)
            continue
        flush()
        out.append(row)
    flush()
    return out


def _last_segment_start(rows: list[FeedRow]) -> int:
    """Erste Zeile des zuletzt gedrehten Turns — hinter der letzten Antwort.

    Gesucht wird die zweite Grenze von hinten: die letzte ist die Antwort
    selbst, und ihre Denk- und Tool-Zeilen stehen davor.
    """
    last: int | None = None
    for idx in range(len(rows) - 1, -1, -1):
        if rows[idx].kind not in _GROUP_BOUNDARIES:
            continue
        if last is None:
            last = idx
            continue
        return idx + 1
    return 0


class ChatPage(QWidget):
    """Chat tab - existing ChatWindow logic as a widget."""

    def __init__(
        self,
        session: ChatSession,
        confirm: ConfirmBridge,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.confirm = confirm
        self.confirm.ask.connect(self.on_confirm_request)
        self.session.set_confirm_hook(self.confirm.confirm)

        self._worker: ChatWorker | None = None
        self._ctx_probe: ContextProbeWorker | None = None
        self._ctx: dict | None = None
        self._last_user = ""
        self._can_retry = False
        self._busy = False
        self._pending_images: list[dict[str, str]] = []
        self._pulse = 0
        self._model_guard = False
        self._provider_guard = False
        self._stick_bottom = True
        self._view_mode = "chat"  # "chat" | "transcript"
        #: ``(Session-ID, cwd)`` wenn ein lebendes fremdes Transkript offen ist —
        #: dann geht ein Turn an das Harness, nicht an die ChatSession.
        self._live_qwen: tuple[str, str] | None = None
        # Follow-up-Vorschläge (Owner 2027-01-02): nach jedem fehlerfreien Turn
        # sagt das Modell die nächste Nachricht als Chip voraus.
        self._followup_worker: FollowupWorker | None = None
        self._followup_gen = 0
        self._last_turn_failed = False
        # Laufender Turn über den qwen-Harness? Dann bleibt die Antwort im
        # NCC-Chat stehen und die qwen-Session-Id wird mitgeschrieben.
        self._qwen_turn = False
        # ask_id -> Feed-Zeile der Frage-Karte; der Worker steht bis auf eine
        # Antwort Still. Adressiert über die Zeile, nicht über ein Widget: das
        # entsteht erst, wenn die Karte sichtbar wird.
        self._ask_rows: dict[str, int] = {}
        # Der Feed ist virtuell: Zeilen-Indizes sind die Adresse, Widgets gibt es
        # nur für Sichtbares (plus gepinnte Live-Zeilen). Siehe window/feed_view.py.
        self._stream_idx: int | None = None
        self._think_idx: int | None = None
        self._think_text = ""
        self._last_trace_idx: int | None = None

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self.sidebar = SessionSidebar()
        self.sidebar.new_requested.connect(self.on_new_session)
        self.sidebar.import_requested.connect(self._open_qwen_import)
        self.sidebar.session_selected.connect(self._load_session_id)
        self.sidebar.session_deleted.connect(self._on_session_deleted)
        splitter.addWidget(self.sidebar)

        chat_host = QWidget()
        layout = QVBoxLayout(chat_host)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Provider"))
        self.provider_combo = QComboBox()
        self.provider_combo.setMinimumWidth(140)
        self.provider_combo.currentIndexChanged.connect(self.on_provider_changed)
        bar.addWidget(self.provider_combo)

        def _bar_icon(theme: str, tip: str, fallback: str) -> QToolButton:
            btn = QToolButton()
            btn.setAutoRaise(True)
            btn.setToolTip(tip)
            icon = QIcon.fromTheme(theme)
            if not icon.isNull():
                btn.setIcon(icon)
            else:
                btn.setText(fallback)
            return btn

        self.provider_add_btn = _bar_icon("list-add", "Add provider", "+")
        self.provider_add_btn.clicked.connect(self.on_add_provider)
        bar.addWidget(self.provider_add_btn)
        self.provider_edit_btn = _bar_icon("document-edit", "Edit provider", "✎")
        self.provider_edit_btn.clicked.connect(self.on_edit_provider)
        bar.addWidget(self.provider_edit_btn)

        bar.addWidget(QLabel("Model"))
        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(170)
        self.model_combo.currentIndexChanged.connect(self.on_model_changed)
        bar.addWidget(self.model_combo)

        bar.addWidget(QLabel("Harness"))
        self.harness_combo = QComboBox()
        self.harness_combo.setMinimumWidth(100)
        self.harness_combo.setToolTip(
            "Default harness for agent / coding turns (auto → qwen/dsh when installed)"
        )
        for key, label in (
            ("auto", "auto"),
            ("native", "native"),
            ("qwen", "qwen"),
            ("dsh", "dsh"),
        ):
            self.harness_combo.addItem(label, key)
        from core.store.preferences import get_default_harness_mode

        mode = get_default_harness_mode()
        hi = self.harness_combo.findData(mode)
        if hi >= 0:
            self.harness_combo.setCurrentIndex(hi)
        self.harness_combo.currentIndexChanged.connect(self._on_harness_changed)
        bar.addWidget(self.harness_combo)
        self.harness_resolved_lbl = QLabel("")
        self.harness_resolved_lbl.setStyleSheet("color: palette(mid); font-size: 11px;")
        bar.addWidget(self.harness_resolved_lbl)
        self._refresh_harness_resolved()

        # Owner (2027-01-02): Berechtigungs-Wahlfeld wie in VSCode — wie viel
        # Recht der aktuelle Chat hat. Wirkt nur mit Harness qwen; native bleibt
        # Control-Plane und fragt bei Writes ohnehin per Dialog nach. Kein
        # Label: die Combo-Texte erklären sich selbst, und die Toolbar ist eng.
        self.approval_combo = QComboBox()
        self.approval_combo.setMinimumWidth(110)
        for key, label in (
            ("default", "Ask Approval"),
            ("auto-edit", "Auto Edit"),
            ("auto", "Classifier"),
            ("yolo", "Full Access (yolo)"),
        ):
            self.approval_combo.addItem(label, key)
        from core.store.preferences import get_chat_approval_mode

        ai = self.approval_combo.findData(get_chat_approval_mode())
        if ai >= 0:
            self.approval_combo.setCurrentIndex(ai)

        def _on_approval(_i: int = 0) -> None:
            from core.store.preferences import set_chat_approval_mode

            set_chat_approval_mode(str(self.approval_combo.currentData() or "yolo"))

        self.approval_combo.currentIndexChanged.connect(_on_approval)
        bar.addWidget(self.approval_combo)
        self._refresh_approval_state()

        # Owner (2027-01-02): Arbeitsordner pro Chat sichtbar und schaltbar —
        # Chats gehören oft zu unterschiedlichen Projekten. Der Chip zeigt den
        # wirksamen Ordner; ein Klick wählt einen (Verlauf + Dialog). Pro Chat
        # gemerkt, neue Chats erben den letzten benutzten.
        self.cwd_btn = QToolButton()
        self.cwd_btn.clicked.connect(self._pick_cwd)
        bar.addWidget(self.cwd_btn)
        self._refresh_cwd_label()

        new_btn = QPushButton("New")
        new_btn.setToolTip("Start a new chat session")
        new_btn.clicked.connect(self.on_new_session)
        bar.addWidget(new_btn)

        open_btn = QPushButton("Sessions")
        open_btn.setToolTip("Browse all sessions (dialog)")
        open_btn.clicked.connect(self.on_open_session)
        bar.addWidget(open_btn)

        self.view_btn = QPushButton("Transcript")
        self.view_btn.setToolTip(
            "Document view of this conversation — select across messages, Ctrl+C"
        )
        self.view_btn.clicked.connect(self.toggle_view)
        bar.addWidget(self.view_btn)

        self.ctx_lbl = QLabel("")
        self.ctx_lbl.setStyleSheet("color: palette(mid); font-size: 11px;")
        self.ctx_lbl.hide()
        bar.addWidget(self.ctx_lbl)

        self.compact_btn = QPushButton("Compact")
        self.compact_btn.setToolTip(
            "Summarise the older turns now so the window has room again.\n"
            "Automatic compaction already runs before a request would overflow."
        )
        self.compact_btn.clicked.connect(self.on_compact_context)
        bar.addWidget(self.compact_btn)


        # Owner (2027-01-01): bei kleinerem Fenster dürfen Toolbar-Elemente
        # nicht überlappen/abschneiden. Die Leiste läuft in einen horizontalen
        # Scrollbereich (Buttons behalten ihr sizeHint, Text bleibt komplett),
        # statt im HBox zu kollabieren.
        bar_host = QWidget()
        bar_host.setLayout(bar)
        bar_scroll = QScrollArea()
        bar_scroll.setWidget(bar_host)
        bar_scroll.setWidgetResizable(False)
        bar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        bar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bar_scroll.setFrameStyle(QFrame.Shape.NoFrame)
        bar_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(bar_scroll)

        # Virtueller Feed (Owner, 2027-01-01): nur sichtbare Zeilen existieren
        # als Widgets. Der alte Weg baute jede Nachricht als Live-Widget in ein
        # QVBoxLayout — gemessen 109 s und 2,6 GB RAM für eine 5145-Nachrichten-
        # Session, und der Lauf endete im OOM-Killer.
        self.feed_view = FeedView(
            self._build_feed_widget,
            parent=self,
            updater=self._update_feed_widget,
            placeholder=self._build_placeholder,
        )
        self.feed_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.feed_view.verticalScrollBar().valueChanged.connect(self._on_scroll_moved)
        # QScrollBar kennt kein maximumChanged — rangeChanged ist das nächste
        # Signal dieser Art und deckt beide Enden ab.
        self.feed_view.verticalScrollBar().rangeChanged.connect(
            lambda *_args: self._follow_bottom()
        )
        from core.store.preferences import get_scroll_step

        self.feed_view.set_scroll_step(get_scroll_step())

        # Empty landing (no fake chat bubble / no copy icon)
        self.landing = QLabel()
        self.landing.setObjectName("nccLanding")
        self.landing.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.landing.setWordWrap(True)
        self.landing.setTextFormat(Qt.TextFormat.RichText)
        self.landing.setStyleSheet(
            "QLabel#nccLanding {"
            "  color: palette(window-text);"
            "  padding: 48px 32px;"
            "  font-size: 14px;"
            "}"
        )

        self.chat_stack = QStackedWidget()
        self.chat_stack.addWidget(self.feed_view)
        self.chat_stack.addWidget(self.landing)
        self.transcript = TranscriptView()
        self.transcript.set_copy_handlers(
            self.copy_entire_chat_plain, self.copy_entire_chat_markdown
        )
        self.chat_stack.addWidget(self.transcript)
        layout.addWidget(self.chat_stack, stretch=1)

        self.busy_bar = QProgressBar()
        self.busy_bar.setObjectName("nccBusy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.hide()
        layout.addWidget(self.busy_bar)

        self.status = QLabel("")
        self.status.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.status.hide()
        layout.addWidget(self.status)

        self.attach_label = QLabel("")
        self.attach_label.setStyleSheet("color: palette(mid);")
        self.attach_label.hide()
        layout.addWidget(self.attach_label)

        self.followup_bar = FollowupBar()
        self.followup_bar.picked.connect(self._pick_followup)
        layout.addWidget(self.followup_bar)

        row = QHBoxLayout()
        self.attach_btn = QPushButton("Img")
        self.attach_btn.setToolTip("Attach image (vision models only)")
        self.attach_btn.setFixedSize(48, 90)
        self.attach_btn.clicked.connect(self.on_attach)
        row.addWidget(self.attach_btn)

        self.composer = Composer()
        self.composer.setObjectName("nccComposer")
        self.composer.setPlaceholderText("Message NCC...  Enter send / Shift+Enter newline")
        self.composer.setFixedHeight(90)
        self.composer.setMinimumWidth(120)
        self.composer.submit.connect(self.on_send)
        row.addWidget(self.composer, stretch=1)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setFixedSize(90, 90)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.on_stop)
        row.addWidget(self.stop_btn)

        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setToolTip("Resend the last message after an error")
        self.retry_btn.setFixedSize(90, 90)
        self.retry_btn.clicked.connect(self.on_retry)
        self.retry_btn.setEnabled(False)
        row.addWidget(self.retry_btn)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("nccSend")
        self.send_btn.setFixedSize(100, 90)
        self.send_btn.clicked.connect(self.on_send)
        row.addWidget(self.send_btn)
        layout.addLayout(row)

        splitter.addWidget(chat_host)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 800])
        root.addWidget(splitter)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(450)
        self._pulse_timer.timeout.connect(self._pulse_status)

        self._models_worker: ModelsFetchWorker | None = None
        self._models_fetch_gen = 0
        self._auth_prompt_open = False
        self._think_block: ThinkingBlock | None = None
        self._think_started_at: float | None = None

        self._populate_providers()
        # Seed combo from settings only — GET /models runs in background.
        self._populate_models(fetch=False)
        self._update_vision_ui()
        self._replay_history_bubbles()
        self.sidebar.refresh(self.session.session_id)
        self._refresh_landing()
        QTimer.singleShot(0, self._start_models_fetch)

    def _landing_text(self) -> str:
        writes = "on" if self.session.settings.writes_enabled else "off"
        rebuild = "on" if self.session.settings.allow_rebuild else "off"
        return (
            "<p style='font-size:22px;font-weight:700;margin:0 0 12px 0'>NCC Assistant</p>"
            "<p style='margin:0 0 8px 0'>Ask about your NixOS Control Center configuration.</p>"
            f"<p style='margin:0;opacity:0.85'>Config writes: <b>{writes}</b> · "
            f"System rebuilds: <b>{rebuild}</b><br/>"
            "Dangerous tools ask for confirmation in this window.</p>"
        )

    def _refresh_landing(self) -> None:
        """Show centered landing when there is no visible chat yet (chat view only)."""
        if self._view_mode == "transcript":
            self.chat_stack.setCurrentWidget(self.transcript)
            return
        if self.feed_view.row_count() == 0:
            self.landing.setText(self._landing_text())
            self.chat_stack.setCurrentWidget(self.landing)
        else:
            self.chat_stack.setCurrentWidget(self.feed_view)

    @Slot()
    def toggle_view(self) -> None:
        if self._view_mode == "chat":
            self._view_mode = "transcript"
            self.view_btn.setText("Chat")
            self.view_btn.setToolTip("Back to bubble chat (live streaming)")
            self._rebuild_transcript()
            self.chat_stack.setCurrentWidget(self.transcript)
        else:
            self._view_mode = "chat"
            self.view_btn.setText("Transcript")
            self.view_btn.setToolTip(
                "Document view of this conversation — select across messages, Ctrl+C"
            )
            self._refresh_landing()

    def _rebuild_transcript(self) -> None:
        self.transcript.rebuild(
            self.session.messages,
            title=self.session.title or "Conversation",
            streaming=bool(self._busy),
        )

    def _maybe_refresh_transcript(self) -> None:
        if self._view_mode == "transcript":
            self._rebuild_transcript()

    def copy_entire_chat_plain(self) -> None:
        text = format_messages_plaintext(
            self.session.messages, include_system=False, include_tools=True
        )
        if text:
            QGuiApplication.clipboard().setText(text)

    def copy_entire_chat_markdown(self) -> None:
        text = format_messages_markdown(
            self.session.messages,
            include_system=False,
            include_tools=True,
            title=self.session.title or "Conversation",
        )
        if text:
            QGuiApplication.clipboard().setText(text)

    def copy_from_message_index(self, index: int) -> None:
        text = format_from_index_plaintext(
            self.session.messages, index, include_system=False, include_tools=True
        )
        if text:
            QGuiApplication.clipboard().setText(text)

    def _bubble_context_menu(self, bubble: Bubble, pos) -> None:
        menu = QMenu(self)
        menu.addAction(
            "Copy message",
            lambda: QGuiApplication.clipboard().setText(bubble.plain_text() or ""),
        )
        idx = bubble.message_index()
        if idx is None:
            idx = self._guess_message_index(bubble)
        if idx is not None:
            menu.addAction(
                "Copy from here",
                lambda i=idx: self.copy_from_message_index(i),
            )
        menu.addAction("Copy entire chat", self.copy_entire_chat_plain)
        menu.addAction("Copy entire chat as Markdown", self.copy_entire_chat_markdown)
        menu.exec(bubble.mapToGlobal(pos))

    def _guess_message_index(self, bubble: Bubble) -> int | None:
        role_l = (bubble._role or "").lower()
        want = "user" if role_l == "you" else "assistant" if role_l == "assistant" else None
        if not want:
            return None
        needle = (bubble.plain_text() or "").strip()
        last: int | None = None
        for i, msg in enumerate(self.session.messages):
            if not isinstance(msg, dict) or msg.get("role") != want:
                continue
            body = message_plaintext(msg)
            if needle and needle in body:
                last = i
            elif not needle:
                last = i
        return last

    def _wire_bubble_menu(self, bubble: Bubble) -> None:
        bubble.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bubble.customContextMenuRequested.connect(
            lambda pos, b=bubble: self._bubble_context_menu(b, pos)
        )

    def _populate_providers(self) -> None:
        self._provider_guard = True
        self.provider_combo.clear()
        providers = ensure_seeded()
        current_ep = self.session.settings.endpoint
        current_id = None
        match = find_provider_by_endpoint(current_ep)
        if match:
            current_id = match.id
        for p in providers:
            self.provider_combo.addItem(p.name, p.id)
        idx = self.provider_combo.findData(current_id) if current_id else -1
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        elif self.provider_combo.count():
            self.provider_combo.setCurrentIndex(0)
        self._provider_guard = False

    def _populate_models(self, *, fetch: bool = True) -> None:
        self._model_guard = True
        self.model_combo.clear()
        if fetch:
            models = self.session.refresh_models()
        else:
            models = list(self.session.available_models)
        current = self.session.settings.model or (
            self.session.model_label
            if self.session.model_label not in ("auto", "unset", "auto (unavailable)")
            else None
        )
        if not models and current:
            models = [{"id": current, "vision": self.session.current_model_vision()}]
        if not models:
            # Keep the combo usable while /models is loading or failing.
            self.model_combo.addItem("auto", "")
            self._model_guard = False
            return
        for m in models:
            mid = m.get("id") or ""
            label = mid + ("  (vision)" if m.get("vision") else "")
            self.model_combo.addItem(label, mid)
        idx = self.model_combo.findData(current) if current else -1
        if idx < 0 and current:
            for i in range(self.model_combo.count()):
                if self.model_combo.itemData(i) == current:
                    idx = i
                    break
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)
        elif self.model_combo.count():
            self.model_combo.setCurrentIndex(0)
            mid = self.model_combo.currentData()
            if mid:
                self.session.set_model(str(mid))
                set_last_model(str(mid))
        self._model_guard = False

    def closeEvent(self, event) -> None:  # noqa: N802
        # A QThread destroyed while it is still running is fatal in Qt, and every worker here is a
        # child of this page — so closing the window during a model fetch, a chat send or a context
        # probe used to end the process with "QThread: Destroyed while thread is still running"
        # (seen as SIGABRT at interpreter exit). Ask each one to stop and wait, bounded: a worker
        # still running after the bound is left alone rather than destroyed, which costs a thread
        # and not the run's audit trail.
        for worker in self.findChildren(QThread):
            worker.requestInterruption()
            worker.quit()
            if not worker.wait(THREAD_STOP_WAIT_MS):
                worker.setParent(None)
        super().closeEvent(event)

    def _start_models_fetch(self) -> None:
        self._models_fetch_gen += 1
        gen = self._models_fetch_gen
        self.model_combo.setToolTip("Loading models…")
        worker = ModelsFetchWorker(self.session.settings, self)
        self._models_worker = worker

        def _ok(models: object, g: int = gen) -> None:
            if g != self._models_fetch_gen:
                return
            self._on_models_loaded(models)

        def _fail(message: str, is_auth: bool = False, g: int = gen) -> None:
            if g != self._models_fetch_gen:
                return
            self._on_models_failed(message, is_auth=is_auth)

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_fail)
        worker.start()

    @Slot(object)
    def _on_models_loaded(self, models: object) -> None:
        if not isinstance(models, list):
            return
        self.session.available_models = list(models)
        self.model_combo.setToolTip("")
        self._populate_models(fetch=False)
        self._update_vision_ui()

    def _on_models_failed(self, message: str, *, is_auth: bool = False) -> None:
        from core.runtime.llm import is_auth_failure_message

        auth = is_auth or is_auth_failure_message(message)
        short = message.strip().splitlines()[0] if message.strip() else "unknown error"
        if auth:
            tip = (
                "Auth failed — API key missing/expired. "
                "Update credentials to refresh the model list."
            )
            self.model_combo.setToolTip(f"{tip}\n\n{message}")
            # Do not keep a stale last_model as if the gateway still serves it.
            self.session.available_models = []
            self._model_guard = True
            self.model_combo.clear()
            self.model_combo.addItem("(auth required — update API key)", "")
            self._model_guard = False
            self.status.setText(
                f"Auth failed — update API key to load models ({short})"
            )
            self.status.show()
            if not getattr(self, "_auth_prompt_open", False):
                self._auth_prompt_open = True
                QTimer.singleShot(0, self._prompt_models_reauth)
            return

        self.model_combo.setToolTip(f"Could not list models: {message}")
        # Non-auth failure: keep configured model selectable as offline fallback.
        if not self.session.available_models and self.session.settings.model:
            self.session.available_models = [
                {
                    "id": self.session.settings.model,
                    "vision": self.session.current_model_vision(),
                }
            ]
            self._populate_models(fetch=False)
        self.status.setText(f"Model list unavailable — {short}")
        self.status.show()

    def _prompt_models_reauth(self) -> None:
        """Offer credential update after /models auth failure."""
        try:
            self.session.settings = prompt_auth_dialog(self.session.settings, self)
            self.session.attach_runtime(
                ToolRuntime(self.session.settings, confirm_hook=self.confirm.confirm)
            )
            self.status.setText("Auth updated — refreshing models…")
            self.status.show()
            self._populate_models(fetch=False)
            self._update_meta()
            QTimer.singleShot(0, self._start_models_fetch)
        except RuntimeError:
            self.status.setText(
                "Auth cancelled — model list stale until you update the API key"
            )
            self.status.show()
        finally:
            self._auth_prompt_open = False

    def refresh_providers_ui(self) -> None:
        """Called from Settings after provider list edits."""
        self._populate_providers()

    def _build_step_child(self, item: object) -> QWidget | None:
        """Eine Kindzeile eines Arbeitsgangs bauen (Aufklappen in der Gruppe)."""
        if not isinstance(item, dict):
            return None
        kind = str(item.get("kind") or "")
        payload = item.get("payload")
        if not kind or not isinstance(payload, dict):
            return None
        return self._build_feed_widget(FeedRow(kind, dict(payload)), -1)

    def _replay_history_bubbles(self) -> None:
        """Verlauf in Zeilen übersetzen — Widgets baut erst der Feed beim Scrollen.

        Früher stand hier ein Widget pro Nachricht; eine 5145-Nachrichten-Session
        kostete 109 s und 2,6 GB RAM. Jetzt entsteht die Zeilentabelle in einem
        Lauf, und der Feed instanziiert nur, was im Viewport liegt.
        """
        # Map tool_call_id / name → args from the preceding assistant message.
        pending_args: dict[str, object] = {}
        rows: list[FeedRow] = []

        for idx, msg in enumerate(self.session.messages):
            role = msg.get("role")
            if role == "system":
                continue
            content = msg.get("content")
            text = ""
            if isinstance(content, str):
                text = content
            elif isinstance(content, list):
                bits = []
                for p in content:
                    if isinstance(p, dict) and p.get("type") == "text":
                        bits.append(p.get("text") or "")
                text = "\n".join(bits) or "[multimodal message]"
            if role == "user":
                rows.append(
                    FeedRow(
                        KIND_BUBBLE,
                        {
                            "role": "You",
                            "text": text,
                            "markdown": False,
                            "message_index": idx,
                        },
                    )
                )
            elif role == "assistant":
                thinking = msg.get("thinking")
                if isinstance(thinking, str) and thinking.strip():
                    # Importierte Sessions tragen ihren Gedankengang als
                    # eigenen Schlüssel; der Live-Stream baut die Zeile selbst.
                    rows.append(
                        FeedRow(
                            KIND_THINKING,
                            {
                                "text": thinking,
                                "finished": True,
                                "message_index": idx,
                            },
                        )
                    )
                for tc in msg.get("tool_calls") or []:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") or {}
                    name = str(fn.get("name") or "")
                    raw = fn.get("arguments") or "{}"
                    try:
                        args = json.loads(raw) if isinstance(raw, str) else raw
                    except json.JSONDecodeError:
                        args = {"_raw": raw}
                    tid = str(tc.get("id") or name)
                    if tid:
                        pending_args[tid] = args
                    if name:
                        pending_args[name] = args
                # Skip tool-only shells (empty content + tool_calls).
                if not text.strip() and (msg.get("tool_calls") or []):
                    continue
                if not text.strip():
                    continue
                rows.append(
                    FeedRow(
                        KIND_BUBBLE,
                        {
                            "role": "Assistant",
                            "text": text,
                            "markdown": True,
                            "message_index": idx,
                        },
                    )
                )
            elif role == "tool":
                name = str(msg.get("name") or "tool")
                tid = str(msg.get("tool_call_id") or "")
                args = pending_args.pop(tid, None)
                if args is None:
                    args = pending_args.pop(name, {})
                rows.append(
                    FeedRow(
                        KIND_TOOL,
                        {
                            "name": name,
                            "args": args if args is not None else {},
                            "result": text,
                            "message_index": idx,
                        },
                    )
                )
        self._reset_live_rows()
        self.feed_view.set_rows(_group_runs(rows))

    def _reset_live_rows(self) -> None:
        """Zeiger der laufenden Sitzung verwerfen (Session-Wechsel / New)."""
        self._stream_idx = None
        self._think_idx = None
        self._think_text = ""
        self._last_trace_idx = None
        self._think_block = None
        self._think_started_at = None
        self._ask_rows = {}
        # Chips der alten Sitzung dürfen nicht in der neuen landen.
        self._followup_gen += 1
        self.followup_bar.clear()
        self._last_turn_failed = False

    # ------------------------------------------------------ Feed-Widget-Factory

    def _build_feed_widget(self, row: FeedRow, _idx: int) -> QWidget | None:
        """Widget für eine Zeile — der Feed ruft das nur für Sichtbares auf."""
        from core.store.preferences import get_trace_density

        payload = row.payload
        if row.kind == KIND_GROUP:
            from core.store.preferences import get_trace_density

            items = payload.get("items")
            if not isinstance(items, list) or not items:
                return None
            return StepGroupWidget(
                items,
                child_factory=self._build_step_child,
                compact=get_trace_density() == "compact",
            )
        if row.kind == KIND_BUBBLE:
            bubble = Bubble(
                str(payload.get("role") or "Assistant"),
                str(payload.get("text") or ""),
                markdown=bool(payload.get("markdown", False)),
                pixmap=payload.get("pixmap"),
            )
            index = payload.get("message_index")
            if isinstance(index, int):
                bubble.set_message_index(index)
            self._wire_bubble_menu(bubble)
            return bubble
        if row.kind == KIND_THINKING:
            block = ThinkingBlock(
                compact=bool(payload.get("compact")),
                expand_while_streaming=bool(payload.get("expand_while_streaming")),
            )
            text = str(payload.get("text") or "")
            if text:
                block.append_text(text)
            if payload.get("finished"):
                block.finish(seconds=payload.get("seconds"))
            return block
        if row.kind == KIND_TOOL:
            trace = ToolTraceWidget(
                str(payload.get("name") or "tool"),
                payload.get("args") or {},
                compact=bool(payload.get("compact")),
            )
            result = str(payload.get("result") or "")
            if result:
                trace.set_result(result)
            index = payload.get("message_index")
            self._wire_tool_menu(trace, index if isinstance(index, int) else None)
            return trace
        if row.kind == KIND_ASK:
            event = dict(payload.get("event") or {})
            ask_id = str(event.get("ask_id") or "")
            card = AskWidget(
                event,
                on_answer=lambda text, aid=ask_id: self._answer_ask(aid, text),
                compact=get_trace_density() == "compact",
            )
            if payload.get("settled"):
                card.set_answered(payload.get("answer"))
            return card
        return None

    def _build_placeholder(self, row: FeedRow, _idx: int) -> QWidget | None:
        """Billiger Verteter für Zeilen, die während des Scrollens neu herein kommen.

        Ein echtes Zeilen-Widget (Markdown, Denk-Block, Tool-Spur) kostet
        gemessen ~4 ms; ein QLabel 0,4 ms. Laufen die Zeilen herein, während
        der Nutzer scrollt, zeigt die Zeile erst diesen Vertreter und wird
        nach der Bewegung stückweise scharfgestellt.
        """
        if row.kind == KIND_TOOL:
            text = str(row.payload.get("name") or "tool")
        elif row.kind == KIND_THINKING:
            text = "Denken…"
        elif row.kind == KIND_GROUP:
            items = row.payload.get("items")
            count = len(items) if isinstance(items, list) else 0
            text = f"{count} step{'s' if count != 1 else ''}"
        else:
            text = str(row.payload.get("text") or "")
        if not text.strip():
            return None
        label = QLabel(text[:_PLACEHOLDER_CHARS])
        label.setStyleSheet("color: #8b949e;")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        return label

    def _update_feed_widget(self, row: FeedRow, widget: QWidget, _idx: int) -> None:
        """Laufendes Widget an den Zeileninhalt angleichen (Streaming)."""
        payload = row.payload
        text = str(payload.get("text") or "")
        if row.kind == KIND_BUBBLE and isinstance(widget, Bubble):
            if widget._markdown:
                widget.set_markdown(text)
            elif isinstance(widget.body, QLabel):
                widget.body.setText(text)
            index = payload.get("message_index")
            if isinstance(index, int):
                widget.set_message_index(index)
        elif row.kind == KIND_THINKING:
            widget.clear()
            widget.append_text(text)
        elif row.kind == KIND_TOOL and isinstance(widget, ToolTraceWidget):
            widget.set_result(str(payload.get("result") or ""))

    def _wire_tool_menu(self, trace, message_index: int | None) -> None:
        trace.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        def _menu(pos, t=trace, mid=message_index) -> None:
            menu = QMenu(self)
            menu.addAction(
                "Copy message",
                lambda: QGuiApplication.clipboard().setText(t._payload()),
            )
            if mid is not None:
                menu.addAction(
                    "Copy from here",
                    lambda i=mid: self.copy_from_message_index(i),
                )
            menu.addAction("Copy entire chat", self.copy_entire_chat_plain)
            menu.addAction(
                "Copy entire chat as Markdown", self.copy_entire_chat_markdown
            )
            menu.exec(t.mapToGlobal(pos))

        # Avoid stacking duplicate connections on replay/live reuse.
        try:
            trace.customContextMenuRequested.disconnect()
        except (TypeError, RuntimeError):
            pass
        trace.customContextMenuRequested.connect(_menu)

    def _last_index_for_role(self, role: str) -> int | None:
        last: int | None = None
        for i, msg in enumerate(self.session.messages):
            if isinstance(msg, dict) and msg.get("role") == role:
                last = i
        return last

    def _tag_last_role_bubble(self, bubble: Bubble, role: str) -> None:
        idx = self._last_index_for_role(role)
        if idx is not None:
            bubble.set_message_index(idx)

    def _tag_latest_you_bubble(self) -> None:
        idx = self._last_index_for_role("user")
        if idx is None:
            return
        rows = self.feed_view.rows()
        for i in range(len(rows) - 1, -1, -1):
            row = rows[i]
            if row.kind != KIND_BUBBLE:
                continue
            if str(row.payload.get("role") or "").lower() != "you":
                continue
            row.payload["message_index"] = idx
            widget = self.feed_view.widget_for(i)
            if isinstance(widget, Bubble):
                widget.set_message_index(idx)
            return

    def apply_scroll_prefs(self) -> None:
        """Scroll- und Follow-up-Einstellung aus den Settings übernehmen."""
        from core.store.preferences import (
            get_followup_suggestions,
            get_scroll_step,
        )

        self.feed_view.set_scroll_step(get_scroll_step())
        if not get_followup_suggestions():
            self._followup_gen += 1
            self.followup_bar.clear()

    # ------------------------------------------------- Follow-up-Vorschläge

    def _pick_followup(self, text: str) -> None:
        """Ein Klick füllt den Composer — senden bleibt Nutzerentscheidung."""
        self.composer.setPlainText(text)
        self.composer.setFocus()

    def _maybe_followups(self) -> None:
        """Nach einem fehlerfreien Turn die nächste Nachricht vorhersagen.

        Gate wie bei qwen: Feature an und der letzte Turn ohne Fehler. Der
        Call läuft im Worker — ein hängender Provider darf den Feed nicht
        blockieren, und eine fehlgeschlagene Vorhersage bleibt still leer.
        """
        from core.store.preferences import (
            get_followup_count,
            get_followup_suggestions,
        )

        self._followup_gen += 1
        self.followup_bar.clear()
        if not get_followup_suggestions() or self._last_turn_failed:
            return
        context = self._followup_context()
        if not context:
            return
        gen = self._followup_gen
        from dataclasses import replace

        settings = self.session.settings
        label = self.session.model_label
        if label and label != "auto":
            settings = replace(settings, model=label)
        worker = FollowupWorker(settings, context, get_followup_count(), self)
        worker.finished_ok.connect(lambda items: self._show_followups(gen, items))
        self._followup_worker = worker
        worker.start()

    def _show_followups(self, gen: int, items: list[str]) -> None:
        # Ein Zwischenresultat einer verlassenen Session darf nicht aufploppen.
        if gen != self._followup_gen or not items:
            return
        self.followup_bar.set_suggestions(items)

    def _followup_context(self) -> list[dict]:
        """Die letzten User-/Assistant-Nachrichten — ohne Tool-Spuren."""
        out: list[dict] = []
        for msg in self.session.messages[-12:]:
            role = msg.get("role")
            if role not in ("user", "assistant"):
                continue
            content = str(msg.get("content") or "").strip()
            if not content:
                continue
            out.append({"role": role, "content": content[:2000]})
        return out[-8:]

    def _on_harness_changed(self, _index: int = 0) -> None:
        from core.store.preferences import set_default_harness_mode

        mode = str(self.harness_combo.currentData() or "auto")
        set_default_harness_mode(mode)
        self._refresh_harness_resolved()

    def _refresh_approval_state(self) -> None:
        """Das Approval-Wahlfeld gilt nur, wenn auch qwen den Turn fährt."""
        if not hasattr(self, "approval_combo"):
            return  # __init__ ruft das vor dem Bau des Combos
        on = self.harness_mode() == "qwen"
        self.approval_combo.setEnabled(on)
        self.approval_combo.setToolTip(
            "How much a turn may run on its own. Headless qwen cannot ask —\n"
            "'Ask Approval' means qwen declines what it would have to confirm."
            if on
            else "Only with harness qwen — native stays control-plane."
        )
        if hasattr(self, "cwd_btn"):
            self.cwd_btn.setEnabled(on)

    def _effective_cwd(self) -> str:
        """Der Ordner, in dem qwen-Turns dieses Chats laufen.

        Reihenfolge: Chat-eigener Ordner (pro Projekt gemerkt) → allgemeine
        Einstellung → zuletzt benutzter Ordner → Ordner der letzten Qwen-
        Session → Home.
        """
        from core.store.preferences import get_chat_qwen_cwd, get_qwen_cwd_history

        return (
            self.session.qwen_cwd
            or get_chat_qwen_cwd()
            or (get_qwen_cwd_history() or [""])[0]
            or self._ambient_cwd()
            or str(Path.home())
        )

    def _ambient_cwd(self) -> str:
        """Ordner der zuletzt aktiven Qwen-Session — Projekt-Übernahme.

        Owner (2027-01-02): Chats gehören zu unterschiedlichen Projekten; der
        Ordner soll von selbst mitlaufen, in dem gerade mit qwen Code
        gearbeitet wird — statt in Home zu landen.
        """
        try:
            from harness.transcript import get

            adapter = get(SOURCE_QWEN)
            if adapter is None:
                return ""
            for s in adapter.list_sessions(limit=5) or []:
                cwd = str(s.get("cwd") or "")
                if cwd:
                    return cwd
                sid = str(s.get("id") or "")
                if not sid:
                    continue
                try:
                    cwd = str(adapter.cwd_of(sid) or "")
                except Exception:  # noqa: BLE001 — undeutbare Datei ist egal
                    continue
                if cwd:
                    return cwd
            return ""
        except Exception:  # noqa: BLE001 — keine Übernahme ist kein Absturz
            return ""

    def _refresh_cwd_label(self) -> None:
        if not hasattr(self, "cwd_btn"):
            return
        cwd = self._effective_cwd()
        self.cwd_btn.setText(Path(cwd).name or cwd)
        self.cwd_btn.setToolTip(
            f"Working directory for qwen turns:\n{cwd}\n"
            "Click to switch — each chat remembers its own folder."
        )

    def _pick_cwd(self) -> None:
        from core.store.preferences import get_qwen_cwd_history

        menu = QMenu(self)
        history = get_qwen_cwd_history()
        for path in history[:6]:
            act = menu.addAction(Path(path).name or path)
            act.setToolTip(path)
            act.triggered.connect(lambda _checked=False, p=path: self._set_cwd(p))
        if history:
            menu.addSeparator()
        other = menu.addAction("Other folder…")
        other.triggered.connect(self._choose_cwd_dialog)
        menu.exec(self.cwd_btn.mapToGlobal(self.cwd_btn.rect().bottomLeft()))

    def _choose_cwd_dialog(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Working directory for qwen", self._effective_cwd()
        )
        if path:
            self._set_cwd(path)

    def _set_cwd(self, path: str) -> None:
        from core.store.preferences import push_qwen_cwd_history

        path = str(path or "").strip()
        if not path:
            return
        push_qwen_cwd_history(path)
        self.session.qwen_cwd = path
        self._refresh_cwd_label()

    def harness_mode(self) -> str:
        return str(self.harness_combo.currentData() or "auto")

    def _refresh_harness_resolved(self) -> None:
        from harness import coding_harness_name, default_harness_name

        mode = self.harness_mode()
        if mode == "auto":
            # Preview coding resolution (what auto uses for coding-like goals)
            resolved = coding_harness_name()
            if resolved == default_harness_name() and resolved == "native":
                self.harness_resolved_lbl.setText("→ native")
            else:
                self.harness_resolved_lbl.setText(f"→ {resolved}")
        else:
            self.harness_resolved_lbl.setText("")
        self._refresh_approval_state()

    def _finish_think_block(self) -> None:
        import time

        if self._think_idx is None:
            return
        secs = None
        if self._think_started_at is not None:
            secs = max(0.0, time.monotonic() - self._think_started_at)
        row = self.feed_view.row_at(self._think_idx)
        if row is not None:
            row.payload["finished"] = True
            row.payload["seconds"] = secs
            self.feed_view.update_row(self._think_idx)
        block = self.feed_view.widget_for(self._think_idx)
        if isinstance(block, ThinkingBlock):
            block.collapse()
        self.feed_view.unpin(self._think_idx)
        self._think_idx = None
        self._think_started_at = None

    def _update_meta(self) -> None:
        """Kept as no-op for call sites; endpoint/key chrome lives in provider editor."""

    def _update_vision_ui(self) -> None:
        vision = self.session.current_model_vision()
        self.attach_btn.setVisible(vision)
        if not vision:
            self._pending_images.clear()
            self._refresh_attach_label()

    def _near_scroll_bottom(self, *, slack: int = 80) -> bool:
        bar = self.feed_view.verticalScrollBar()
        return bar.value() >= bar.maximum() - slack

    @Slot(int)
    def _on_scroll_moved(self, _value: int) -> None:
        # User scrolled away from bottom → stop auto-follow until they send again
        # or scroll back down.
        if self._near_scroll_bottom():
            self._stick_bottom = True
        else:
            self._stick_bottom = False

    def _follow_bottom(self) -> None:
        """Wer unten klebt, bleibt unten — auch wenn das Transcript wächst.

        Der virtuelle Feed schätzt Zeilenhöhen und korrigiert sie später. Jede
        Korrektur verschiebt das Ende, und ein einmaliges Springen nach unten
        landete dadurch wenige Pixel über dem eigentlichen Ende.
        """
        if not self._stick_bottom:
            return
        bar = self.feed_view.verticalScrollBar()
        if bar.value() < bar.maximum():
            self.feed_view.scroll_to_end()

    def _scroll_bottom(self, *, force: bool = False) -> None:
        """Follow new content when stuck to bottom; force on send / errors."""
        if not force and not self._stick_bottom and not self._near_scroll_bottom():
            return

        def _go() -> None:
            self.feed_view.scroll_to_end()

        # Layout often updates after this call — defer so we hit the real maximum.
        QTimer.singleShot(0, _go)

    def _add_bubble(
        self,
        role: str,
        text: str,
        *,
        markdown: bool = False,
        pixmap: QPixmap | None = None,
        scroll: bool = True,
        message_index: int | None = None,
    ) -> Bubble | None:
        """Neue Chat-Zeile — das Widget entsteht erst, wenn sie sichtbar wird."""
        idx = self.feed_view.append_row(
            KIND_BUBBLE,
            {
                "role": role,
                "text": text,
                "markdown": markdown,
                "pixmap": pixmap,
                "message_index": message_index,
            },
        )
        self._refresh_landing()
        if scroll:
            force = role.lower() in ("you", "error")
            if force:
                self._stick_bottom = True
            self._scroll_bottom(force=force or self._stick_bottom)
        return self.feed_view.widget_for(idx)

    def _tag_stream_bubble(self, role: str) -> None:
        if self._stream_idx is None:
            return
        idx = self._last_index_for_role(role)
        row = self.feed_view.row_at(self._stream_idx)
        if idx is None or row is None:
            return
        row.payload["message_index"] = idx
        widget = self.feed_view.widget_for(self._stream_idx)
        if isinstance(widget, Bubble):
            widget.set_message_index(idx)

    def _discard_empty_stream_bubble(self) -> None:
        """Remove a stream bubble that never received text (tool-only rounds)."""
        if self._stream_idx is None:
            return
        row = self.feed_view.row_at(self._stream_idx)
        if row is None:
            self._stream_idx = None
            return
        if str(row.payload.get("text") or "").strip():
            return
        # Der Stream steht immer am Ende — nur dort darf remove_last greifen.
        if self._stream_idx == self.feed_view.row_count() - 1:
            self.feed_view.remove_last()
        else:
            self.feed_view.unpin(self._stream_idx)
        self._stream_idx = None
        self._refresh_landing()

    def _set_activity(self, text: str | None) -> None:
        if not text:
            self.busy_bar.hide()
            self.status.hide()
            self.status.setText("")
            self._pulse_timer.stop()
            return
        self.busy_bar.show()
        self.status.show()
        self.status.setText(text + "...")
        self._pulse = 0
        if not self._pulse_timer.isActive():
            self._pulse_timer.start()
        # Status stays in the footer bar only — no extra bubble (avoids duplicate chrome).
        # Do NOT scroll here — status updates during tool expand would yank the view.

    def _pulse_status(self) -> None:
        if not self.status.isVisible():
            return
        base = self.status.text().rstrip(".")
        self._pulse = (self._pulse + 1) % 4
        shown = base + ("." * self._pulse if self._pulse else "...")
        self.status.setText(shown)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_btn.setEnabled(not busy)
        self.attach_btn.setEnabled(not busy and self.attach_btn.isVisible())
        self.composer.setReadOnly(busy)
        self.model_combo.setEnabled(not busy)
        self.provider_combo.setEnabled(not busy)
        self.provider_add_btn.setEnabled(not busy)
        self.provider_edit_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.compact_btn.setEnabled(not busy)
        if busy:
            self.retry_btn.setEnabled(False)
        elif not busy:
            self._set_activity(None)
            self._stream_idx = None
            # Keep retry enabled only after an error (set in on_fail / error event).
            if not getattr(self, "_can_retry", False):
                self.retry_btn.setEnabled(False)

    def _refresh_attach_label(self) -> None:
        n = len(self._pending_images)
        if n == 0:
            self.attach_label.hide()
            return
        names = ", ".join(img.get("name") or "image" for img in self._pending_images)
        self.attach_label.setText(f"Attached ({n}): {names}")
        self.attach_label.show()

    def _paint_ctx(self) -> None:
        """Toolbar chip: how full the window is. `~` marks an estimated reading."""
        report = self._ctx
        if not report or not report.get("window"):
            self.ctx_lbl.hide()
            return
        used = int(report.get("used") or 0)
        window = int(report.get("window") or 0)
        percent = int(report.get("percent") or 0)
        threshold = int(report.get("threshold") or 0)
        near = percent >= int(report.get("threshold_percent") or 100)
        wave = "~" if report.get("basis") == "estimate" else ""
        self.ctx_lbl.setText(f"ctx {wave}{percent}%")
        self.ctx_lbl.setStyleSheet(
            "font-size: 11px; font-weight: 700;"
            if near
            else "color: palette(mid); font-size: 11px;"
        )
        tip = (
            f"{used:,} / {window:,} tokens ({percent}%)\n"
            f"free: {int(report.get('free') or 0):,} · "
            f"compaction at {threshold:,} tokens "
            f"({'automatic' if report.get('auto') else 'manual only'})\n"
            f"window via {report.get('window_source')} · "
            f"measured by {report.get('basis')}\n"
            f"{int(report.get('messages') or 0)} messages"
        )
        if report.get("compactions"):
            tip += f" · {report['compactions']} compacted"
        self.ctx_lbl.setToolTip(tip)
        self.ctx_lbl.show()

    def _invalidate_ctx(self) -> None:
        """New conversation, model or endpoint → the previous reading means nothing."""
        self._ctx = None
        self._paint_ctx()
        QTimer.singleShot(0, self._probe_context)

    def _probe_context(self) -> None:
        """Off the UI thread — detecting the window talks HTTP to the gateway."""
        if self._busy or self._ctx_probe is not None:
            return
        worker = ContextProbeWorker(self.session, self)
        worker.finished_ok.connect(self._on_ctx_report)
        worker.finished.connect(self._ctx_probe_done)
        worker.finished.connect(worker.deleteLater)
        self._ctx_probe = worker
        worker.start()

    def _ctx_probe_done(self) -> None:
        self._ctx_probe = None

    def _on_ctx_report(self, report: object) -> None:
        probe = self._ctx_probe
        if not isinstance(report, dict) or probe is None:
            return
        if probe.session_id != self.session.session_id:
            return  # session switched while probing — that reading is stale
        self._ctx = report
        self._paint_ctx()

    @Slot()
    def on_compact_context(self) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self._set_activity("Compacting context")
        self._worker = ChatWorker(self.session, compact=True, parent=self)
        self._worker.event.connect(self.on_event)
        self._worker.failed.connect(self.on_fail)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @Slot(int)
    def on_model_changed(self, _index: int) -> None:
        if self._model_guard:
            return
        mid = self.model_combo.currentData()
        if mid:
            self.session.set_model(str(mid))
            set_last_model(str(mid))
            self._update_vision_ui()
            self._update_meta()
        else:
            self.session.set_model(None)
            self._update_vision_ui()
            self._update_meta()
        self._invalidate_ctx()

    @Slot(int)
    def on_provider_changed(self, _index: int) -> None:
        if self._provider_guard:
            return
        pid = self.provider_combo.currentData()
        if not pid:
            return
        prov = get_provider(str(pid))
        if prov is None:
            return
        settings = apply_provider_settings(self.session.settings, prov)
        settings = with_cached_credentials(settings)
        self.session.settings = settings
        self.session.attach_runtime(
            ToolRuntime(settings, confirm_hook=self.confirm.confirm)
        )
        set_last_provider(prov.id, prov.endpoint)
        self.session.drop_context_meter()
        self._populate_models(fetch=False)
        self._update_vision_ui()
        self._invalidate_ctx()
        QTimer.singleShot(0, self._start_models_fetch)

    @Slot()
    def on_add_provider(self) -> None:
        if self._busy:
            return
        prov = edit_provider_dialog(self, provider=None)
        if prov is None:
            return
        self.refresh_providers_ui()
        idx = self.provider_combo.findData(prov.id)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)

    @Slot()
    def on_edit_provider(self) -> None:
        if self._busy:
            return
        pid = self.provider_combo.currentData()
        if not pid:
            QMessageBox.information(self, "NCC AI", "Select a provider first.")
            return
        prov = get_provider(str(pid))
        if prov is None:
            return
        updated = edit_provider_dialog(self, provider=prov)
        if updated is None:
            return
        self.refresh_providers_ui()
        idx = self.provider_combo.findData(updated.id)
        if idx >= 0:
            self._provider_guard = True
            self.provider_combo.setCurrentIndex(idx)
            self._provider_guard = False
        # Re-apply in case endpoint/headers/key changed
        settings = apply_provider_settings(self.session.settings, updated)
        settings = with_cached_credentials(settings)
        self.session.settings = settings
        self.session.attach_runtime(
            ToolRuntime(settings, confirm_hook=self.confirm.confirm)
        )
        set_last_provider(updated.id, updated.endpoint)
        self.session.drop_context_meter()
        self._populate_models(fetch=False)
        self._update_vision_ui()
        self._invalidate_ctx()
        QTimer.singleShot(0, self._start_models_fetch)

    @Slot(str)
    def _on_session_deleted(self, session_id: str) -> None:
        if session_id == self.session.session_id:
            self.on_new_session()
        else:
            self.sidebar.refresh(self.session.session_id)

    @Slot()
    def on_new_session(self) -> None:
        if self._busy:
            return
        # Ein neuer Chat ist ein neues Projekt: die qwen-Kette (und ihr Ordner)
        # darf nicht aus dem alten Chat mitgerissen werden — sonst läuft der
        # neue Chat im Projektordner des Vorgängers.
        self.session.qwen_session_id = ""
        self.session.qwen_cwd = ""
        self.session.reset_conversation()
        self.feed_view.clear()
        self._reset_live_rows()
        self._invalidate_ctx()
        self._refresh_landing()
        self._refresh_cwd_label()
        self.sidebar.show_source(SOURCE_NCC, self.session.session_id)
        self._maybe_refresh_transcript()

    @Slot()
    def _open_qwen_import(self) -> None:
        """Owner (2027-01-01): qwen-Session als Verlauf importieren ("+"-Button)."""
        if self._busy:
            return
        from window.qwen_import import list_qwen_sessions, import_messages
        from core.runtime.history import save_session, new_session_id

        sessions = list_qwen_sessions()
        dlg = QDialog(self)
        dlg.setWindowTitle("Qwen-Session importieren")
        dlg.resize(560, 420)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Eine Qwen-Code-Session als Verlauf übernehmen:"))
        lst = QListWidget()
        for s in sessions:
            item = QListWidgetItem(
                f"{s['title']}\n{s['id'][:8]}… · {s['started'][:10]} · {s['cwd']}"
            )
            item.setData(Qt.ItemDataRole.UserRole, s)
            lst.addItem(item)
        lay.addWidget(lst, stretch=1)
        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        lay.addWidget(box)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        item = lst.currentItem()
        if not item:
            return
        s = item.data(Qt.ItemDataRole.UserRole)
        msgs = import_messages(s["id"])
        if not msgs:
            QMessageBox.warning(
                self, "NCC AI", "Keine Nachrichten in dieser Qwen-Session gefunden."
            )
            return
        sid = new_session_id()
        save_session(
            {
                "id": sid,
                "title": (s["title"] or "Qwen")[:60],
                "messages": msgs,
                "model": "",
                "source": SOURCE_QWEN,
                "qwen_session_id": s["id"],
            }
        )
        self.sidebar.show_source(SOURCE_QWEN)
        self._load_session_id(sid)

    @Slot()
    def on_open_session(self) -> None:
        if self._busy:
            return
        picker = SessionPicker(self)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        if picker.choice == "new" or not picker.choice:
            self.on_new_session()
            return
        self._load_session_id(picker.choice)

    @Slot(str)
    def _load_session_id(self, session_id: str) -> None:
        if self._busy:
            return
        if session_id == self.session.session_id:
            return
        data = load_session(session_id)
        if not data:
            if self._open_live_session(session_id):
                return
            QMessageBox.warning(self, "NCC AI", "Could not load session.")
            self.sidebar.refresh(self.session.session_id)
            return
        self._live_qwen = None
        model = data.get("model")
        settings = self.session.settings
        if model:
            from dataclasses import replace
            settings = replace(settings, model=model)
        # Reuse model catalog — do NOT GET /models on every chat switch (UI freeze).
        prev_models = list(self.session.available_models)
        self.session = ChatSession.create(
            settings,
            interactive_auth=False,
            confirm_hook=self.confirm.confirm,
            messages=data.get("messages") or [],
            session_id=data.get("id"),
            title=data.get("title"),
            refresh_models=False,
            available_models=prev_models,
        )
        # qwen-Kette mitnehmen: hat dieser Chat schon Turns über den
        # qwen-Harness gedreht, fährt die nächste Runde dieselbe Session.
        self.session.qwen_session_id = str(data.get("qwen_session_id") or "")
        self.session.qwen_cwd = str(data.get("qwen_cwd") or "")
        self._refresh_cwd_label()
        # Cards from the previous session belong to a worker that no longer exists.
        self.feed_view.clear()
        self._reset_live_rows()
        self._populate_models(fetch=False)
        self._update_vision_ui()
        self._replay_history_bubbles()
        self._refresh_landing()
        # Ein altes Transcript öffnet sich bei der letzten Nachricht — wer
        # zurückliest, scrollet hoch, sonst wäre der Blick mitten in der
        # Geschichte ohne Anlass.
        self._stick_bottom = True
        self._scroll_bottom(force=True)
        self.sidebar.show_source(
            str(data.get("source") or SOURCE_NCC), self.session.session_id
        )
        self._maybe_refresh_transcript()
        self._invalidate_ctx()

    def _open_live_session(self, session_id: str) -> bool:
        """Ein fremdes Transkript bei jedem Öffnen frisch lesen (Owner 2027-01-02).

        Eine Kopie im Assistant-Store altert still: gemessen stand in einer
        19:49 importierten Session keine einzige Denk- oder Tool-Zeile mehr,
        obwohl dieselbe Qwen-Datei 1 499 Denk-Parts trug. Gelesen wird deshalb
        bei der Quelle — und geschrieben wird in sie zurück per
        ``--resume``, nie von NCC aus.
        """
        from harness.transcript import get

        adapter = get(SOURCE_QWEN)
        if adapter is None:
            return False
        try:
            messages = adapter.load(session_id)
        except Exception:  # noqa: BLE001 — eine undeutbare Datei ist kein Absturz
            return False
        if not messages:
            return False
        cwd = ""
        try:
            cwd = adapter.cwd_of(session_id)
        except Exception:  # noqa: BLE001
            cwd = ""
        prev_models = list(self.session.available_models)
        self.session = ChatSession.create(
            self.session.settings,
            interactive_auth=False,
            confirm_hook=self.confirm.confirm,
            messages=messages,
            title=f"Qwen · {session_id[:8]}",
            refresh_models=False,
            available_models=prev_models,
        )
        self.session.read_only = True
        # Der Chip zeigt den Ordner der lebenden Quelle, nicht den Home-Default.
        self.session.qwen_cwd = cwd
        self._live_qwen = (session_id, cwd)
        self._refresh_cwd_label()
        self.feed_view.clear()
        self._reset_live_rows()
        self._populate_models(fetch=False)
        self._update_vision_ui()
        self._replay_history_bubbles()
        self._refresh_landing()
        self._stick_bottom = True
        self._scroll_bottom(force=True)
        self.sidebar.show_source(SOURCE_QWEN, session_id)
        self._invalidate_ctx()
        return True

    def _reload_live_session(self) -> None:
        """Nach einem Turn den Stand aus der Quelle nachziehen."""
        if not self._live_qwen:
            return
        session_id = self._live_qwen[0]
        self._open_live_session(session_id)
        # Auch in der lebenden Session: nach dem Nachziehen wieder vorhersagen.
        self._maybe_followups()

    @Slot(dict)
    def on_confirm_request(self, payload: dict) -> None:
        detail = payload.get("detail") or ""
        text = f"{payload.get('summary', '')}\n\n{detail}"
        box = QMessageBox(self)
        box.setIcon(
            QMessageBox.Icon.Warning
            if payload.get("level") == "rebuild"
            else QMessageBox.Icon.Question
        )
        box.setWindowTitle(str(payload.get("title") or "Confirm"))
        box.setText(str(payload.get("summary") or "Confirm?"))
        box.setInformativeText(text[:3500])
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        ok = box.exec() == QMessageBox.StandardButton.Yes
        self.confirm.resolve(ok)

    @Slot()
    def on_attach(self) -> None:
        if not self.session.current_model_vision():
            QMessageBox.information(
                self,
                "NCC AI",
                "Current model does not advertise vision. Pick a vision model first.",
            )
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Attach image",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp)",
        )
        for path in paths:
            p = Path(path)
            try:
                raw = p.read_bytes()
            except OSError as exc:
                QMessageBox.warning(self, "NCC AI", f"Cannot read {p.name}: {exc}")
                continue
            if len(raw) > MAX_IMAGE_BYTES:
                QMessageBox.warning(self, "NCC AI", f"{p.name} > 8 MiB - skipped.")
                continue
            mime, _ = mimetypes.guess_type(str(p))
            if not mime or not mime.startswith("image/"):
                mime = "image/png"
            self._pending_images.append(
                {
                    "mime": mime,
                    "data_b64": base64.b64encode(raw).decode("ascii"),
                    "name": p.name,
                    "path": str(p),
                }
            )
        self._refresh_attach_label()

    @Slot()
    def on_stop(self) -> None:
        self.session.request_cancel()
        self.status.setText("Cancelling...")

    def _arm_retry(self, enabled: bool = True) -> None:
        self._can_retry = bool(enabled) and bool(self._last_user)
        self.retry_btn.setEnabled(self._can_retry and not self._busy)

    @Slot()
    def on_retry(self) -> None:
        """Resend last prompt after error without duplicating a You bubble."""
        if self._busy:
            return
        text = (self._last_user or "").strip()
        if not text:
            return
        # Orphan user row left by a non-LLMError path — drop before resend.
        msgs = self.session.messages
        if msgs and msgs[-1].get("role") == "user":
            content = msgs[-1].get("content")
            if content == text or (
                isinstance(content, str) and content.strip() == text
            ):
                msgs.pop()
        self._can_retry = False
        self.retry_btn.setEnabled(False)
        self._stick_bottom = True
        self._set_busy(True)
        self._set_activity(f"Retrying with {self.session.model_label}")
        self._worker = ChatWorker(self.session, text, [], self)
        self._worker.event.connect(self.on_event)
        self._worker.failed.connect(self.on_fail)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @Slot()
    def on_send(self) -> None:
        if self._busy:
            return
        text = self.composer.toPlainText().strip()
        images = list(self._pending_images)
        if not text and not images:
            return
        if images and not self.session.current_model_vision():
            QMessageBox.warning(
                self,
                "NCC AI",
                "Images attached but model is not vision-capable. Remove images or switch model.",
            )
            return
        self._last_user = text
        self._can_retry = False
        self._last_turn_failed = False
        self._followup_gen += 1
        self.followup_bar.clear()
        self.composer.clear()
        self._pending_images.clear()
        self._refresh_attach_label()
        self._stick_bottom = True
        self._set_busy(True)
        self._set_activity(f"Waiting for {self.session.model_label}")

        pix = None
        if images:
            try:
                pix = QPixmap(images[0]["path"])
            except Exception:
                pix = None
        preview = text or "(image)"
        if images and text:
            preview = f"{text}\n[{len(images)} image(s)]"
        elif images:
            preview = f"[{len(images)} image(s)]"
        self._add_bubble("You", preview, pixmap=pix)
        self._scroll_bottom(force=True)
        QTimer.singleShot(0, self._tag_latest_you_bubble)

        if self._live_qwen:
            # Lebende Qwen-Session: der Turn geht an qwen selbst, das schreibt
            # seine Datei weit — NCC liest danach nach.
            session_id, cwd = self._live_qwen
            self._worker = QwenResumeWorker(text, session_id, cwd, self)
        elif self.harness_mode() == "qwen":
            # Owner (2027-01-02): Harness qwen fährt den Turn — qwen bringt
            # seine eigenen Tools mit. Die Geschichte bleibt im NCC-Chat
            # (user/assistant), die Werkzeug-Kette trägt qwen selbst (--resume).
            from core.store.preferences import get_chat_approval_mode

            history = list(self.session.messages)
            self.session.messages.append({"role": "user", "content": text})
            # Resume findet qwen's Session nur in ihrem Ordner — der Chat-Ordner
            # schlägt daher die allgemeine Einstellung.
            cwd = self._effective_cwd()
            self.session.qwen_cwd = cwd
            self._qwen_turn = True
            self._worker = ChatQwenWorker(
                text,
                cwd,
                get_chat_approval_mode(),
                self.session.qwen_session_id or None,
                history,
                self,
            )
        else:
            self._worker = ChatWorker(self.session, text, images, self)
        self._worker.event.connect(self.on_event)
        self._worker.failed.connect(self.on_fail)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @Slot(object)
    def on_event(self, event: object) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("kind")
        if kind == "user":
            return
        if kind == "assistant_start":
            self._set_activity(f"Streaming from {self.session.model_label}")
            # Lazy bubble on first token — do not show a fake "Generating…" wall.
            self._discard_empty_stream_bubble()
        elif kind == "thinking_delta":
            piece = event.get("text") or ""
            if not piece:
                return
            import time

            from core.store.preferences import (
                get_expand_thinking_while_streaming,
                get_trace_density,
            )

            self._set_activity("Thinking…")
            if self._think_idx is None:
                self._think_started_at = time.monotonic()
                self._think_text = ""
                self._think_idx = self.feed_view.append_row(
                    KIND_THINKING,
                    {
                        "text": "",
                        "compact": get_trace_density() == "compact",
                        "expand_while_streaming": get_expand_thinking_while_streaming(),
                    },
                )
                self.feed_view.pin(self._think_idx)
            self._think_text += piece
            row = self.feed_view.row_at(self._think_idx)
            if row is not None:
                row.payload["text"] = self._think_text
                self.feed_view.update_row(self._think_idx)
            self._scroll_bottom()
        elif kind == "assistant_delta":
            piece = event.get("text") or ""
            if not piece:
                return
            # Collapse thinking when answer tokens start
            self._finish_think_block()
            if self._stream_idx is None:
                self._add_bubble("Assistant", piece, markdown=True)
                self._stream_idx = self.feed_view.row_count() - 1
                self.feed_view.pin(self._stream_idx)
            else:
                row = self.feed_view.row_at(self._stream_idx)
                if row is not None:
                    row.payload["text"] = str(row.payload.get("text") or "") + piece
                    self.feed_view.update_row(self._stream_idx)
            self._scroll_bottom()
        elif kind == "assistant":
            self._set_activity(None)
            self._finish_think_block()
            text = event.get("text") or ""
            if event.get("streamed") and self._stream_idx is not None:
                row = self.feed_view.row_at(self._stream_idx)
                if row is not None:
                    row.payload["text"] = text
                    self.feed_view.update_row(self._stream_idx)
                # Tag with last assistant message index once committed to session.
                self._tag_stream_bubble("assistant")
                self.feed_view.unpin(self._stream_idx)
                self._stream_idx = None
            elif text.strip():
                self._discard_empty_stream_bubble()
                b = self._add_bubble("Assistant", text, markdown=True)
                self._tag_last_role_bubble(b, "assistant")
            else:
                self._discard_empty_stream_bubble()
            if self._qwen_turn and text.strip():
                # Der qwen-Turn schreibt sein Werkzeug-Transcript selbst; im
                # NCC-Chat bleibt die Antwort als Geschichte stehen.
                self.session.messages.append({"role": "assistant", "content": text})
            self._update_meta()
        elif kind == "qwen_session":
            sid = str(event.get("session_id") or "")
            if (
                sid
                and not self.session.read_only
                and self.session.qwen_session_id != sid
            ):
                # Erste Antwort einer qwen-Kette: ab jetzt dreht die nächste
                # Runde dieselbe qwen-Session weiter (--resume).
                self.session.qwen_session_id = sid
                self.session.persist()
        elif kind == "tool":
            self._discard_empty_stream_bubble()
            from core.store.preferences import get_trace_density

            self._set_activity(f"Running {event.get('name') or 'tool'}")
            self._last_trace_idx = self.feed_view.append_row(
                KIND_TOOL,
                {
                    "name": str(event.get("name")),
                    "args": event.get("args"),
                    "result": "",
                    "compact": get_trace_density() == "compact",
                },
            )
            self.feed_view.pin(self._last_trace_idx)
            self._scroll_bottom()
        elif kind == "ask":
            self._show_ask_card(dict(event))
        elif kind == "tool_result":
            body = event.get("text") or ""
            if self._last_trace_idx is not None:
                row = self.feed_view.row_at(self._last_trace_idx)
                if row is not None:
                    row.payload["result"] = body
                    # Index of the tool message just appended in session.
                    row.payload["message_index"] = self._last_index_for_role("tool")
                    self.feed_view.update_row(self._last_trace_idx)
                self.feed_view.unpin(self._last_trace_idx)
                self._last_trace_idx = None
            else:
                from core.store.preferences import get_trace_density

                self.feed_view.append_row(
                    KIND_TOOL,
                    {
                        "name": str(event.get("name") or "tool"),
                        "args": {},
                        "result": body,
                        "message_index": self._last_index_for_role("tool"),
                        "compact": get_trace_density() == "compact",
                    },
                )
            if event.get("name") == "propose_config_patch" or '"diff"' in body[:400]:
                try:
                    data = json.loads(body) if body.strip().startswith("{") else None
                except json.JSONDecodeError:
                    data = None
                if isinstance(data, dict) and data.get("diff"):
                    from widgets.pages import DiffReviewDialog

                    dlg = DiffReviewDialog([data], self)
                    if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_paths:
                        QMessageBox.information(
                            self,
                            "Diff review",
                            "Selected: "
                            + ", ".join(dlg.selected_paths)
                            + "\nAsk the assistant to apply with confirm, or use Rollback assistant.",
                        )
        elif kind == "context":
            self._ctx = dict(event)
            self._paint_ctx()
            if event.get("compacted"):
                saved = int(event.get("saved") or 0)
                self._add_bubble(
                    "Status", f"Context compacted — ~{saved:,} tokens freed."
                )
        elif kind == "status":
            self._set_activity(str(event.get("text") or "Working"))
        elif kind == "error":
            self._last_turn_failed = True
            self._set_activity(None)
            self._discard_empty_stream_bubble()
            self._settle_ask_cards()
            self._add_bubble("Error", event.get("text") or "")
            self._arm_retry(True)
            self._maybe_reauth(str(event.get("text") or ""))
            self._maybe_refresh_transcript()
        elif kind == "run_spawn":
            title = str(event.get("title") or event.get("name") or "Subagent")
            self._set_activity(f"Subagent: {title}")
            self._add_bubble("Status", f"Spawned nested run: {title}", markdown=False)
        elif kind == "done":
            self._set_activity(None)
            self._qwen_turn = False
            self._finish_think_block()
            self._discard_empty_stream_bubble()
            self._settle_ask_cards()
            self._collapse_last_turn()
            self._update_meta()
            self.session.persist()
            if self._live_qwen:
                # Was qwen geschrieben hat, steht ab jetzt in seiner Datei —
                # der Feed zieht nach statt die Live-Events weiterzuzeigen.
                QTimer.singleShot(0, self._reload_live_session)
                return
            self.sidebar.refresh(self.session.session_id)
            self._maybe_refresh_transcript()
            self._maybe_followups()

    def _collapse_last_turn(self) -> None:
        """Den gerade gedrehten Arbeitsgang einklappen.

        Laufen darf er sichtbar bleiben — wer zusieht, will sehen, was gerade
        gelesen wird. Erst wenn der Turn fertig ist, wird er eine Zeile.
        """
        rows = self.feed_view.rows()
        start = _last_segment_start(rows)
        segment = rows[start:]
        if not segment:
            return
        grouped = _group_runs(segment)
        if len(grouped) == len(segment):
            return
        self.feed_view.splice_rows(start, len(segment), grouped)

    def _show_ask_card(self, event: dict) -> None:
        """Render one `ask_user` question; its chips release the parked tool call."""
        self._discard_empty_stream_bubble()
        self._set_activity("Waiting for your answer")
        ask_id = str(event.get("ask_id") or "")
        idx = self.feed_view.append_row(KIND_ASK, {"event": event})
        # Die Karte muss anklickbar bleiben, auch wenn der Nutzer wegscrollt.
        self.feed_view.pin(idx)
        self._ask_rows[ask_id] = idx
        self._scroll_bottom()

    def _settle_ask_card(self, ask_id: str, text: str | None) -> None:
        """Karte schließen — auf der Zeile, damit ein späterer rebuild sie hält."""
        idx = self._ask_rows.get(ask_id)
        row = self.feed_view.row_at(idx) if idx is not None else None
        if row is None:
            return
        row.payload["settled"] = True
        row.payload["answer"] = text
        self.feed_view.update_row(idx)
        card = self.feed_view.widget_for(idx)
        if isinstance(card, AskWidget):
            card.set_answered(text)

    def _answer_ask(self, ask_id: str, text: str | None) -> None:
        # The tool blocks on this; nothing else in the GUI can un-park the worker.
        self._settle_ask_card(ask_id, text)
        self.session.answer_ask(ask_id, text)

    def _settle_ask_cards(self) -> None:
        """Close every card the run left open — no one can answer them any more."""
        for ask_id in list(self._ask_rows):
            row = self.feed_view.row_at(self._ask_rows[ask_id])
            if row is not None and not row.payload.get("settled"):
                self._settle_ask_card(ask_id, None)

    def _maybe_reauth(self, err: str) -> None:
        low = err.lower()
        if "401" not in low and "403" not in low and "unauthorized" not in low:
            return
        try:
            self.session.settings = prompt_auth_dialog(self.session.settings, self)
            self.session.attach_runtime(
                ToolRuntime(self.session.settings, confirm_hook=self.confirm.confirm)
            )
            self.session.drop_context_meter()
            self._populate_models(fetch=False)
            self._update_meta()
            self._invalidate_ctx()
            QTimer.singleShot(0, self._start_models_fetch)
            if self._last_user:
                self.composer.setPlainText(self._last_user)
        except RuntimeError:
            pass

    @Slot(str)
    def on_fail(self, message: str) -> None:
        self._set_activity(None)
        self._add_bubble("Error", message)
        self._arm_retry(True)

    @Slot()
    def _on_worker_finished(self) -> None:
        self._set_busy(False)
        if getattr(self, "_can_retry", False):
            self.retry_btn.setEnabled(True)
        self.composer.setFocus()


class AssistantPanel(QWidget):
    """Embeddable AI tabs (Chat / Agent / Tools / Jobs / Schedules / Settings)."""

    def __init__(
        self,
        session: ChatSession,
        confirm: ConfirmBridge,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.confirm = confirm
        self.setObjectName("nccRoot")
        self.setStyleSheet(
            """
            QWidget#nccRoot { background: palette(window); }
            QScrollArea { border: none; background: transparent; }
            QTextEdit#nccComposer {
              border: 1px solid palette(mid); border-radius: 10px;
              padding: 8px; background: palette(base);
            }
            QPushButton {
              border-radius: 8px; font-weight: 600; padding: 6px 10px;
            }
            QProgressBar#nccBusy {
              border: none; border-radius: 3px; background: palette(alternate-base);
              max-height: 6px;
            }
            QProgressBar#nccBusy::chunk { background: palette(highlight); border-radius: 3px; }
            QTabWidget::pane { border: 1px solid palette(mid); border-radius: 4px; }
            QTabBar::tab { padding: 8px 16px; }
            QTabBar::tab:selected { background: palette(highlight); color: palette(highlighted-text); }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        header = QHBoxLayout()
        title = QLabel("NCC AI Assistant")
        f = QFont()
        f.setPointSize(16)
        f.setBold(True)
        title.setFont(f)
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, stretch=1)

        self.chat_page = ChatPage(session, confirm)
        self.tabs.addTab(self.chat_page, "Chat")
        self.agent_page = AgentPage(confirm)
        self.tabs.addTab(self.agent_page, "Agent")
        self.templates_page = TemplatesPage()
        self.tabs.addTab(self.templates_page, "Workflows")
        self.tools_page = ToolsPage()
        self.tabs.addTab(self.tools_page, "Tools")
        self.jobs_page = JobsPage()
        self.tabs.addTab(self.jobs_page, "Jobs")
        # No separate "Daily/Workflows board" tab — templates + cron only.
        self.schedules_page = SchedulesPage()
        self.tabs.addTab(self.schedules_page, "Cron")
        self.plugins_page = PluginsPage()
        self.tabs.addTab(self.plugins_page, "Plugins")
        self.settings_page = SettingsPage()
        self.settings_page.providers_changed.connect(self.chat_page.refresh_providers_ui)
        self.settings_page.chat_prefs_changed.connect(self.chat_page.apply_scroll_prefs)
        self.tabs.addTab(self.settings_page, "Settings")


class MainWindow(QMainWindow):
    """Main window wrapping AssistantPanel."""

    def __init__(
        self,
        session: ChatSession,
        confirm: ConfirmBridge,
    ) -> None:
        super().__init__()
        self.session = session
        self.confirm = confirm
        self.setWindowTitle("NCC AI Assistant")
        self.setMinimumSize(720, 520)
        self.panel = AssistantPanel(session, confirm)
        self.setCentralWidget(self.panel)
        self.chat_page = self.panel.chat_page
        self._geom_timer = QTimer(self)
        self._geom_timer.setSingleShot(True)
        self._geom_timer.setInterval(400)
        self._geom_timer.timeout.connect(self._persist_geometry)
        self._restore_geometry()

    def _settings(self):
        from PySide6.QtCore import QSettings

        return QSettings("NixOSControlCenter", "ncc-assistant")

    def _restore_geometry(self) -> None:
        raw = self._settings().value("window/geometry")
        if raw is not None and self.restoreGeometry(raw):
            return
        self.resize(1000, 800)

    def _persist_geometry(self) -> None:
        self._settings().setValue("window/geometry", self.saveGeometry())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.isVisible():
            self._geom_timer.start()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self._geom_timer.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._persist_geometry()
        super().closeEvent(event)


def create_assistant_panel(
    settings: Settings | None = None,
    *,
    parent: QWidget | None = None,
    skip_session_picker: bool = True,
) -> QWidget:
    """Embeddable AI panel for the NCC root shell."""
    settings = apply_startup_preferences(
        settings or Settings.from_env(client_mode="chat")
    )
    # Do not probe the gateway on open (blocks UI when nginx/LLM is slow).
    # Anthropic always needs a key; local openai-compatible often does not.
    try:
        if not settings.api_key and settings.api == "anthropic":
            settings = prompt_auth_dialog(settings)
    except RuntimeError as exc:
        box = QWidget(parent)
        lay = QVBoxLayout(box)
        lay.addWidget(QLabel(f"AI unavailable: {exc}"))
        return box

    confirm = ConfirmBridge()
    session_kwargs: dict = {
        "interactive_auth": False,
        "confirm_hook": confirm.confirm,
        "refresh_models": False,
    }
    if not skip_session_picker:
        picker = SessionPicker()
        if picker.exec() != QDialog.DialogCode.Accepted:
            box = QWidget(parent)
            lay = QVBoxLayout(box)
            lay.addWidget(QLabel("Session picker cancelled."))
            return box
        if picker.choice and picker.choice != "new":
            data = load_session(picker.choice)
            if data:
                from dataclasses import replace
                if data.get("model"):
                    settings = replace(settings, model=data["model"])
                session_kwargs.update(
                    messages=data.get("messages") or [],
                    session_id=data.get("id"),
                    title=data.get("title"),
                )
    try:
        session = ChatSession.create(settings, **session_kwargs)
    except Exception as exc:  # noqa: BLE001 — show panel even if LLM is down
        box = QWidget(parent)
        lay = QVBoxLayout(box)
        lay.addWidget(QLabel(f"AI session failed: {exc}"))
        return box
    return AssistantPanel(session, confirm, parent=parent)


def apply_contrast_palette(app) -> None:
    """Design „A · Kontrast Pro" (Owner, 2027-01-01).

    Das komplette UI zieht seine Farben aus ``palette(...)``-Rollen, daher
    genügt eine globale QPalette-Umstellung, um das flach-schwarze Aussehen in
    ein gestaffeltes, kontraststarkes Dunkel zu führen: sichtbare Rahmen über
    ``Mid``, gestaffelte Flächen über Window/Base/AlternateBase, heller Text und
    ein kräftiger Blau-Akzent über Highlight.
    """
    from PySide6.QtGui import QColor, QPalette

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0d1117"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#f0f6fc"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#161b22"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#1c2330"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#f0f6fc"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#9db4c8"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#1c2330"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#f0f6fc"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#1f6feb"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#58a6ff"))
    pal.setColor(QPalette.ColorRole.Mid, QColor("#3d444d"))
    pal.setColor(QPalette.ColorRole.Light, QColor("#3d444d"))
    pal.setColor(QPalette.ColorRole.Dark, QColor("#0a0c10"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1c2330"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f0f6fc"))
    app.setPalette(pal)

    # Owner (2027-01-01): Buttons klar abgrenzen — sichtbarer Rahmen + Hover
    # für alle Push-Buttons (Send/Retry/Stop/Toolbar), Send als gefüllter
    # Akzent. App-QSS gilt nur wo kein Widget-eigenes QSS liegt.
    app.setStyleSheet(
        "QPushButton { border: 1px solid #3d444d; border-radius: 8px;"
        "  background: #1c2330; color: #f0f6fc; padding: 6px 14px; }"
        "QPushButton:hover { border-color: #58a6ff; background: #222a3a; }"
        "QPushButton:pressed { background: #10141b; }"
        "QPushButton:disabled { color: #6b7686; border-color: #2a3140; }"
        "QPushButton#nccSend { background: #1f6feb; border-color: #1f6feb;"
        "  color: #ffffff; font-weight: 600; }"
        "QPushButton#nccSend:hover { background: #3b82f6; }"
        "QPushButton#nccSend:disabled { background: #1c2330; border-color: #2a3140;"
        "  color: #6b7686; }"
        "QPushButton#nccSourceTab { padding: 4px 12px; font-size: 12px; }"
        "QPushButton#nccSourceTab:checked { background: #1f6feb;"
        "  border-color: #1f6feb; color: #ffffff; font-weight: 600; }"
        "QPushButton#nccSourceTab:checked:hover { background: #3b82f6; }"
    )


def run_gui(settings: Settings | None = None) -> int:
    # Der Assistant ist eine On-Demand-App: seine eigenen Pakete sind nicht
    # unter den ncc-gui-Wrapper-Pfaden registriert, daher meldet
    # process_gui_stale() ihn dauerhaft als "stale" und der Generation-Watcher
    # re-exec'te das Fenster endlos (gemessen 2027-01-01). Watcher hier abschalten.
    os.environ.setdefault("NCC_GUI_NO_GENERATION_WATCHER", "1")
    try:
        from ncc_gui.app import ensure_app

        app = ensure_app(sys.argv)
    except ImportError:
        app = QApplication.instance() or QApplication(sys.argv)
    apply_contrast_palette(app)
    app.setApplicationName("NCC AI")
    app.setDesktopFileName("ncc-assistant")

    settings = apply_startup_preferences(
        settings or Settings.from_env(client_mode="chat")
    )

    try:
        if not settings.api_key and settings.api == "anthropic":
            settings = prompt_auth_dialog(settings)
    except RuntimeError as exc:
        QMessageBox.critical(None, "NCC AI", str(exc))
        return 1

    # Owner (2027-01-01): ein bloßes `ncc ai` öffnet den Assistant direkt —
    # kein Startup-Session-Chooser. Chats auswählen/fortsetzen lives im
    # Assistant (History-Sidebar), also startet ein Direkt-Launch einfach
    # eine frische Session.
    confirm = ConfirmBridge()
    session_kwargs: dict = {
        "interactive_auth": False,
        "confirm_hook": confirm.confirm,
        "refresh_models": False,
    }

    try:
        session = ChatSession.create(settings, **session_kwargs)
    except RuntimeError as exc:
        QMessageBox.critical(None, "NCC AI", str(exc))
        return 1

    try:
        from ncc_gui.reload import generation_bus, resolve_executable, set_relaunch_argv

        set_relaunch_argv([resolve_executable("ncc-assistant"), "gui"])

        def _soft() -> None:
            try:
                from core.runtime.registry import reload_registry

                reload_registry()
            except Exception:
                pass

        generation_bus().soft_switched.connect(_soft)
    except ImportError:
        pass

    window = MainWindow(session, confirm)
    window.show()
    window.chat_page.composer.setFocus()
    return int(app.exec())
