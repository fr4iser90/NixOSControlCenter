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

The PySide6 import is lazy (inside the call) so ``import voice.confirm`` — and
the stdlib-only test suite — work where PySide6 is absent. The daemon wrapper
bakes PySide6 + the session display env into the service.
"""

from __future__ import annotations

import sys

# Countdown tick granularity (ms). 100 ms keeps the bar/label smooth without
# burning CPU on a dialog that lives a few seconds.
_TICK_MS = 100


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
    from PySide6.QtCore import Qt, QTimer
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

    hint = QLabel("Erkannter Befehl — bei Fehlern editieren, sonst geht er automatisch weg:")
    hint.setWordWrap(True)
    root.addWidget(hint)

    edit = QLineEdit(transcript)
    edit.setClearButtonEnabled(True)
    root.addWidget(edit)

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

    edit.setFocus()
    edit.selectAll()  # garbage transcript → typing replaces it wholesale
    dlg.exec()
    timer.stop()

    return outcome["text"], outcome["ok"]