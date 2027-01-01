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
* offers a **mic button** that re-dictates the field (record → STT → setText)
  in a QThread, so the popup stays responsive while the mic runs; closing the
  dialog stops the recording (``stop_event``).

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

# Countdown tick granularity (ms). 100 ms keeps the bar/label smooth without
# burning CPU on a dialog that lives a few seconds.
_TICK_MS = 100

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
    from PySide6.QtCore import QObject, Qt, QThread, Signal, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QProgressBar,
        QPushButton,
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
        "Erkannter Befehl — editieren pausiert den Timer, "
        "„Mikrofon“ diktiert neu; sonst geht er automatisch weg:"
    )
    hint.setWordWrap(True)
    root.addWidget(hint)

    edit = QLineEdit(transcript)
    edit.setClearButtonEnabled(True)
    root.addWidget(edit)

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
        text = edit.text().strip()
        outcome["text"] = text if text else transcript
        outcome["ok"] = True
        dlg.accept()

    def do_cancel() -> None:
        outcome["ok"] = False
        dlg.reject()

    send_btn.clicked.connect(do_send)
    cancel_btn.clicked.connect(do_cancel)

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

    class _DictationWorker(QObject):
        """Nimmt auf + transkribiert außerhalb des Qt-Event-Loops (Mikro-Button).

        Signals laufen vom Worker-Thread zum Haupt-Thread (Auto-Connection →
        queued): setText darf nie im Worker-Thread laufen.
        """

        done = Signal(str)
        failed = Signal(str)

        def __init__(self, cfg_, stop):
            super().__init__()
            self.cfg_ = cfg_
            self.stop = stop

        def run(self):
            try:
                from . import audio, stt

                wav = audio.record_until_silence(self.cfg_, stop_event=self.stop)
                if self.stop.is_set():
                    return  # Dialog schon zu — verwerfen, ohne Ton
                self.done.emit(stt.transcribe(wav, self.cfg_))
            except Exception as exc:  # noqa: BLE001 — Fehler in die Statuszeile
                if not self.stop.is_set():
                    self.failed.emit(str(exc))

    dict_refs: list = []  # hält Thread/Worker solange das Popup lebt

    def on_dictated(text: str) -> None:
        mic_btn.setEnabled(True)
        dict_status.setText("")
        if text.strip():
            edit.setText(text.strip())  # textChanged → Timer bleibt pausiert
            edit.setFocus()

    def on_dictation_failed(msg: str) -> None:
        mic_btn.setEnabled(True)
        dict_status.setText(f"Diktat fehlgeschlagen: {msg}")

    def start_dictation() -> None:
        # Kein Auto-Send während des Diktats: Aufnahme + STT dauern Sekunden,
        # das alte Transkript darf nicht mitten im Diktat wegfliegen.
        pause_countdown()
        mic_btn.setEnabled(False)
        dict_status.setText("Nehme auf — sprich jetzt …")
        stop = threading.Event()
        thread = QThread()
        worker = _DictationWorker(cfg, stop)
        worker.moveToThread(thread)

        def run_and_quit():
            worker.run()
            thread.quit()  # Event-Loop auch im Stopp-/Verwerfungs-Pfad beenden

        thread.started.connect(run_and_quit)
        worker.done.connect(on_dictated)
        worker.failed.connect(on_dictation_failed)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        dict_refs.append((thread, worker, stop))
        thread.start()

    mic_btn.clicked.connect(start_dictation)

    def on_dialog_closed() -> None:
        # Enter/Esc während eines laufenden Diktats: Aufnahme in der
        # nächsten Frame-Grenze stoppen — sonst bleibt das Mikrofon offen.
        for _thread, _worker, stop in dict_refs:
            stop.set()

    dlg.finished.connect(on_dialog_closed)

    edit.setFocus()
    edit.selectAll()  # garbage transcript → typing replaces it wholesale
    dlg.exec()
    timer.stop()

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