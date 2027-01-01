"""Confirmation popup for voice transcripts (Qt / PySide6).

After STT the daemon shows what it heard in a small always-on-top window so an
STT mishearing can be corrected *before* it reaches the agent. The failure mode
that motivated this: a transcript like ``Christotersdien`` going straight to the
agent and coming back as "Befehl nicht verstanden" — with no channel for the
user to fix it. The agent runtime itself even logs that it has "keinen
Rückfrage-Kanal"; this popup is that channel.

Contract (:func:`confirm_transcript`):

* returns ``(text, ok)`` — ``ok=False`` means the user cancelled (discard the
  turn: no agent call, no TTS); ``ok=True`` means send ``text`` (the original
  transcript or the user's edit).
* **fail-open**: if the popup cannot be shown (no display, Qt cannot start),
  the original transcript is returned with ``ok=True``. The voice flow must
  never block on a missing GUI — a headless daemon degrades to the old
  direct-send behaviour rather than hanging.

The dialog additionally (owner, 2027-01-01):

* **pauses the auto-send countdown on the first edit** (or dictation) —
  correcting a transcript must not race the timer; Enter/Esc finish the turn;
* the transcript field is a **multi-line, auto-growing edit** (owner,
  2027-01-01): long commands stay readable via word-wrap instead of
  scrolling horizontally (min 2 lines, capped at ~8, then scrollable).
  **Enter** still sends — an event filter re-routes it, because QTextEdit
  would eat it as a line break; **Esc** discards the turn via the dialog's
  result code (QDialog's own Esc handling bypasses the cancel button's
  bookkeeping — measured 2027-01-01, Esc used to send the turn anyway);
* offers a **mic button** with two modes (owner, 2027-01-01): a short
  **click** records until silence (as before); **holding** the button
  records while held and the release ends the recording (push-to-talk,
  threshold ``_CLICK_MAX_S``). The dictation is *inserted at the cursor* —
  the existing transcript never disappears. Record → STT runs on a
  dedicated thread (``_DictationThread``, ``run()`` override — the only
  pattern guaranteed to run off the GUI thread in this PySide6 stack), so
  the popup stays responsive; closing the dialog stops the recording and
  discards its audio. Results are marshalled through a **main-thread
  receiver** (``_DictationSink``): plain functions as signal slots run in
  the *sender's* thread — measured 2027-01-01 that froze the dialog (record
  on the main thread) and crashed it (``setText`` off the GUI thread →
  SIGSEGV in ``QLineEdit::paintEvent``).

:func:`show_notification` renders the agent's reply as a small window when
``voice.tts.enable = false`` — same fail-open contract (no display → stderr
log; the journal always keeps the reply).

The PySide6 import is lazy (inside the call) so ``import voice.confirm`` — and
the stdlib-only test suite — work where PySide6 is absent. The daemon wrapper
bakes PySide6 + the session display env into the service.
"""

from __future__ import annotations

import sys
import threading
import time

# Countdown tick granularity (ms). 100 ms keeps the bar/label smooth without
# burning CPU on a dialog that lives a few seconds.
_TICK_MS = 100

# Push-to-talk threshold (s) (owner, 2027-01-01): a press shorter than this
# counts as a click — record until silence, as before; a longer press ends
# the recording when the button is released.
_CLICK_MAX_S = 0.4

# Notification window TTL (ms): auto-close so a walk-away never leaves the
# window — or the turn worker, which waits in exec() — hanging.
_NOTIFICATION_TTL_MS = 15000


def confirm_transcript(transcript: str, cfg) -> tuple[str, bool]:
    """Show the confirmation popup and return ``(text, ok)``.

    ``ok`` is False only on an explicit cancel. Every GUI failure path returns
    ``(transcript, True)`` — send it, never block the voice flow.
    """
    if not getattr(cfg, "confirm_enabled", True):
        return transcript, True
    try:
        return _qt_confirm(transcript, cfg)
    except Exception as exc:  # noqa: BLE001 — no display / Qt start failure → fail-open
        print(
            f"[ncc-voice] Confirm-Popup fehlgeschlagen ({exc}) — Transkript wird direkt gesendet.",
            file=sys.stderr,
        )
        return transcript, True


def _qt_confirm(transcript: str, cfg) -> tuple[str, bool]:
    """Build and run the Qt confirmation dialog. Raises on any GUI failure."""
    from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QProgressBar,
        QPushButton,
        QTextEdit,
        QVBoxLayout,
    )

    # One QApplication per process; the daemon outlives a single turn, so reuse
    # it. sys.argv[:1] keeps Qt from parsing the daemon's own CLI arguments.
    app = QApplication.instance() or QApplication(sys.argv[:1])

    outcome = {"text": transcript, "ok": True}

    dlg = QDialog()
    dlg.setWindowTitle("NCC Voice — Transkript prüfen")
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)

    root = QVBoxLayout(dlg)
    root.setContentsMargins(16, 14, 16, 14)
    root.setSpacing(10)

    hint = QLabel(
        "Erkannter Befehl — editieren pausiert den Timer; „Mikrofon“ fügt "
        "das Diktat an der Cursor-Position ein (Klick = bis zur Stille, "
        "halten = loslassen beendet); sonst geht er automatisch weg:"
    )
    hint.setWordWrap(True)
    root.addWidget(hint)

    # Mehrzeilig + Auto-Wachstum (owner, 2027-01-01): lange Befehle bleiben
    # per Word-Wrap lesbar, statt horizontal zu scrollen (der alte
    # QLineEdit-Weg). Mindesthöhe 2 Zeilen, ab ~8 Zeilen scrollbar.
    edit = QTextEdit()
    edit.setPlainText(transcript)
    edit.setAcceptRichText(False)  # Einfügen soll Fließtext sein, kein Format
    root.addWidget(edit)

    _line_h = edit.fontMetrics().lineSpacing()
    _min_h = _line_h * 2 + 16  # + Rahmen/Margen-Puffer
    _max_h = _line_h * 8 + 16

    def _grow_edit() -> None:
        target = int(edit.document().size().height()) + 16
        target = max(_min_h, min(target, _max_h))
        if abs(edit.height() - target) > 1:
            edit.setFixedHeight(target)
            # Die feste Höhe ändert die Layout-Anforderung; ohne Re-Layout
            # und Resize bleibt der Dialog auf der alten Höhe, und
            # Mikrofon-Knopf & Co. lägen über dem gewachsenen Feld
            # (gemessen 2027-01-01: Überlappung). Deshalb hier erzwingen:
            # invalidate + activate + adjustSize.
            lay = dlg.layout()
            if lay is not None:
                lay.invalidate()
                lay.activate()
            dlg.adjustSize()

    edit.textChanged.connect(_grow_edit)

    mic_btn = QPushButton("Mikrofon  (Diktat)")
    dict_status = QLabel("")
    mic_row = QHBoxLayout()
    mic_row.addWidget(mic_btn)
    mic_row.addStretch(1)
    mic_row.addWidget(dict_status)
    root.addLayout(mic_row)

    bar = QProgressBar()
    bar.setTextVisible(False)
    bar.setRange(0, 1000)
    bar.setValue(1000)
    root.addWidget(bar)

    countdown = QLabel("")
    root.addWidget(countdown)

    send_btn = QPushButton("Senden  (Enter)")
    cancel_btn = QPushButton("Abbrechen  (Esc)")
    send_btn.setDefault(True)
    send_btn.setAutoDefault(True)
    btns = QHBoxLayout()
    btns.addStretch(1)
    btns.addWidget(cancel_btn)
    btns.addWidget(send_btn)
    root.addLayout(btns)

    def do_send() -> None:
        text = edit.toPlainText().strip()
        outcome["text"] = text if text else transcript
        outcome["ok"] = True
        dlg.accept()

    def do_cancel() -> None:
        outcome["ok"] = False
        dlg.reject()

    send_btn.clicked.connect(do_send)
    cancel_btn.clicked.connect(do_cancel)

    class _EnterSends(QObject):
        """Enter im mehrzeiligen Feld löst Senden aus — wie beim alten
        QLineEdit, das Enter nicht konsumierte (der Dialog leitete es an den
        Default-Button weiter). QTextEdit würde es als Zeilenumbruch fressen
        und „Enter = senden" (Label + Gewohnheit) brechen; gemessen
        2027-01-01: sendEvent nach Enter → Text '\\n', Dialog sieht nichts.
        """

        def __init__(self, on_enter):
            super().__init__()
            self._on_enter = on_enter

        def eventFilter(self, obj, event):
            if (
                event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key_Return, Qt.Key_Enter)
            ):
                self._on_enter()
                return True  # konsumieren: senden, kein Umbruch
            return False

    enter_filter = _EnterSends(do_send)
    edit.installEventFilter(enter_filter)

    total_ms = max(1, int(getattr(cfg, "confirm_timeout", 3))) * 1000
    elapsed = [0]

    def tick() -> None:
        elapsed[0] += _TICK_MS
        remaining_ms = max(0, total_ms - elapsed[0])
        bar.setValue(int(remaining_ms / total_ms * 1000))
        countdown.setText(
            f"Automatischer Send in {remaining_ms / 1000:.1f}s"
            "  —  Enter = jetzt, Esc = verwerfen"
        )
        if elapsed[0] >= total_ms:
            timer.stop()
            if getattr(cfg, "confirm_on_timeout", "send") == "cancel":
                do_cancel()
            else:
                do_send()

    timer = QTimer(dlg)
    timer.setTimerType(Qt.PreciseTimer)
    timer.timeout.connect(tick)
    countdown.setText(
        f"Automatischer Send in {total_ms / 1000:.1f}s"
        "  —  Enter = jetzt, Esc = verwerfen"
    )
    timer.start(_TICK_MS)

    def pause_countdown() -> None:
        # Owner (2027-01-01): editieren darf nicht mit dem Auto-Send
        # konkurrieren — die erste Eingabe (oder ein Diktat-Ergebnis)
        # stoppt den Timer; das Popup bleibt bis Enter/Esc stehen.
        timer.stop()
        bar.hide()
        countdown.setText("Timer pausiert  —  Enter = senden, Esc = verwerfen")

    # Erstdrahten NACH dem Initial-Text, damit das Vorbelegen nicht pausiert.
    edit.textChanged.connect(pause_countdown)

    class _DictationThread(QThread):
        """Nimmt auf + transkribiert außerhalb des Qt-Event-Loops (Mikro-Button).

        ``run()`` ist eine C++-virtuelle Methode und läuft damit
        **garantiert** im neuen Thread. Der frühere Aufbau
        (QThread + ``moveToThread``-Worker + ``started.connect``-Closure)
        war in diesem Stack doppelt falsch — gemessen 2027-01-01 mit
        PySide6 6.12 / Qt 6.12:

        * Plain-Funktions-Slots laufen im **Sender-Thread**, nicht im
          GUI-Thread: die ``started``-Closure (Sender = QThread-Objekt,
          Affinität Haupt-Thread) führte Aufnahme + STT im Haupt-Thread
          aus — das Popup fror für die gesamte Diktatdauer ein.
        * ``worker.done`` an eine Plain-Funktion (Sender-Affinität nach
          ``moveToThread`` = QThread) ließ ``setText`` im QThread laufen
          → Heap-Korruption → SIGSEGV in ``QLineEdit::paintEvent`` /
          ``QFontEngineFT::loadGlyphSet`` (Daemon-Coredump 688858;
          Offscreen-Repro mit bit-identischem Backtrace, in Sekunden
          reproduzierbar).

        Ergebnisse gehen deshalb über den :class:`_DictationSink`
        (Haupt-Thread-Empfänger) in den GUI-Thread.

        Zwei Stop-Events (owner, 2027-01-01): ``finish`` beendet die
        Aufnahme — gesetzt durch Push-to-Talk-Loslassen ODER Dialog-Zu;
        ``discard`` (nur Dialog-Zu) verwirft den Ton danach, damit ein
        geschlossenes Popup kein spätes Ergebnis mehr ins GUI legt.
        """

        done = Signal(str)
        failed = Signal(str)

        def __init__(self, cfg_, discard, finish):
            super().__init__()
            self.cfg_ = cfg_
            self.discard = discard
            self.finish = finish

        def run(self):
            try:
                from . import audio, stt

                wav = audio.record_until_silence(self.cfg_, stop_event=self.finish)
                if self.discard.is_set():
                    return  # Dialog schon zu — verwerfen, ohne Ton
                self.done.emit(stt.transcribe(wav, self.cfg_))
            except Exception as exc:  # noqa: BLE001 — Fehler in die Statuszeile
                if not self.discard.is_set():
                    self.failed.emit(str(exc))

    class _DictationSink(QObject):
        """Haupt-Thread-Empfänger für die Thread-Signale.

        Wird im Haupt-Thread konstruiert (Affinität = Haupt-Thread), womit
        Auto-Connection beim Emit aus dem Diktat-Thread auf queued
        umschaltet und die GUI-Mutation sicher im Event-Loop des Dialogs
        landet. Eine Plain-Funktion als Empfänger hat keine Affinität und
        würde im Sender-Thread laufen (SEGV-Beleg im ``_DictationThread``-
        Docstring).
        """

        def __init__(self, on_text, on_fail):
            super().__init__()
            self._on_text = on_text
            self._on_fail = on_fail

        def on_text(self, text: str) -> None:
            self._on_text(text)

        def on_fail(self, msg: str) -> None:
            self._on_fail(msg)

    dict_refs: list = []  # hält (Thread, finish, discard) solange das Popup lebt
    dict_sinks: list = []  # hält die Empfänger, bis ihre Events zugestellt sind
    # Push-to-talk-Zustand (owner, 2027-01-01): Klick = bis zur Stille
    # aufnehmen; gedrückt halten = Loslassen beendet die Aufnahme.
    dict_state = {"active": False, "press_at": None}

    def _reset_mic_button() -> None:
        dict_state["active"] = False
        dict_state["press_at"] = None
        mic_btn.setText("Mikrofon  (Diktat)")

    def on_dictated(text: str) -> None:
        _reset_mic_button()
        dict_status.setText("")
        if text.strip():
            # Owner (2027-01-01): Diktat ADDET — der alte Text bleibt
            # stehen, das Erkannte kommt an die Cursor-Position. insertPlainText
            # ersetzt eine Selektion, also vorher kollabieren (beim Öffnen ist
            # per selectAll alles markiert); am Textende ein Leerzeichen voran,
            # damit Wortfetzen nicht verkleben.
            cursor = edit.textCursor()
            pos = cursor.position()
            cursor.setPosition(pos)  # Selektion kollabieren
            edit.setTextCursor(cursor)
            addition = text.strip()
            current = edit.toPlainText()
            if pos == len(current) and current and not current[-1].isspace():
                addition = " " + addition
            # textChanged → Timer pausiert + Feld wächst mit
            edit.insertPlainText(addition)
            edit.setFocus()

    def on_dictation_failed(msg: str) -> None:
        _reset_mic_button()
        dict_status.setText(f"Diktat fehlgeschlagen: {msg}")

    def start_dictation() -> None:
        # Kein Auto-Send während des Diktats: Aufnahme + STT dauern Sekunden,
        # das alte Transkript darf nicht mitten im Diktat wegfliegen.
        pause_countdown()
        # Button BLEIBT aktiv: er muss das Loslassen (Push-to-talk-Ende)
        # noch empfangen können — geschützt ist das gate über dict_state.
        mic_btn.setText("●  Nehme auf …")
        dict_status.setText("Nehme auf — sprich jetzt …  (loslassen = senden)")
        dict_state["active"] = True
        finish = threading.Event()   # Aufnahme beenden (Loslassen ODER Dialog zu)
        discard = threading.Event()  # Dialog zu → Ton verwerfen
        thread = _DictationThread(cfg, discard, finish)
        # Receiver MUSS ein Haupt-Thread-QObject sein — sonst läuft der Slot
        # im Sender-Thread statt im GUI-Thread (siehe _DictationSink).
        sink = _DictationSink(on_dictated, on_dictation_failed)
        thread.done.connect(sink.on_text)
        thread.failed.connect(sink.on_fail)
        thread.finished.connect(thread.deleteLater)
        dict_refs.append((thread, finish, discard))
        dict_sinks.append(sink)
        thread.start()

    def on_mic_pressed() -> None:
        if dict_state["active"]:
            return  # ein Diktat läuft schon — zweiter Press wird ignoriert
        dict_state["press_at"] = time.monotonic()
        start_dictation()

    def on_mic_released() -> None:
        if not dict_state["active"] or dict_state["press_at"] is None:
            return  # Release ohne eigenen Press (Press lief während eines Diktats)
        held = time.monotonic() - dict_state["press_at"]
        dict_state["press_at"] = None
        if held < _CLICK_MAX_S:
            return  # Klick → wie bisher: bis zur Stille aufnehmen
        # Gedrückt gehalten → Loslassen beendet die Aufnahme; der Ton wird
        # transkribiert (discard bleibt ungesetzt).
        for _thread, finish, _discard in dict_refs:
            finish.set()
        dict_status.setText("Verarbeite Diktat …")

    mic_btn.pressed.connect(on_mic_pressed)
    mic_btn.released.connect(on_mic_released)

    def on_dialog_closed() -> None:
        # Enter/Esc während eines laufenden Diktats: Aufnahme in der
        # nächsten Frame-Grenze stoppen UND verwerfen — sonst bliebe das
        # Mikrofon offen, bzw. ein späteres Ergebnis würde ins geschlossene
        # Popup zurückkehren.
        for _thread, finish, discard in dict_refs:
            finish.set()
            discard.set()

    dlg.finished.connect(on_dialog_closed)

    edit.setFocus()
    edit.selectAll()  # garbage transcript → typing replaces it wholesale
    _grow_edit()
    QTimer.singleShot(0, _grow_edit)  # erneut nach dem ersten Show/Layout-Pass
    result_code = dlg.exec()
    timer.stop()
    if result_code != int(QDialog.DialogCode.Accepted):
        # Esc löst in QDialog direkt reject() aus und umgeht die
        # do_cancel-Buchhaltung — gemessen 2027-01-01: Esc ließ ok=True
        # und der verworfene Turn wurde trotzdem gesendet. Nur Accept
        # (Senden-Knopf/Enter) zählt als Senden; alles andere (Esc,
        # Abbrechen, Fensterschließen) verwirft den Turn.
        outcome["ok"] = False

    return outcome["text"], outcome["ok"]


def show_notification(text: str, cfg) -> None:
    """Show the agent's reply as a small window instead of speaking it.

    Used when ``voice.tts.enable = false`` (owner, 2027-01-01). Fail-open
    like the confirm popup: a GUI failure only logs — the journal keeps the
    reply either way, so the voice flow never blocks on a missing display.
    """
    if not (text or "").strip():
        return
    try:
        _qt_notification(text)
    except Exception as exc:  # noqa: BLE001 — no display / Qt start failure
        print(
            f"[ncc-voice] Notification fehlgeschlagen ({exc}) — Antwort steht im Journal.",
            file=sys.stderr,
        )


def _qt_notification(text: str) -> None:
    """Build and run the reply-notification dialog. Raises on GUI failure."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
    )

    app = QApplication.instance() or QApplication(sys.argv[:1])

    dlg = QDialog()
    dlg.setWindowTitle("NCC Voice — Antwort")
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)

    root = QVBoxLayout(dlg)
    root.setContentsMargins(16, 14, 16, 14)
    root.setSpacing(10)

    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    root.addWidget(label)

    close_btn = QPushButton("Schließen  (Esc)")
    close_btn.setDefault(True)
    btns = QHBoxLayout()
    btns.addStretch(1)
    btns.addWidget(close_btn)
    root.addLayout(btns)

    close_btn.clicked.connect(dlg.accept)
    # Auto-Close: ein weggehender Owner soll das Fenster — und den wartenden
    # Turn-Worker (exec blockiert bis hierher) nicht hängen lassen.
    QTimer.singleShot(_NOTIFICATION_TTL_MS, dlg.accept)
    dlg.exec()