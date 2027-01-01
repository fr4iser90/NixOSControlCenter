"""Voice-Diktat-Threaden — Regression für den Live-SEGV vom 2027-01-01.

Der Confirm-Popup diktiert über einen QThread (Mikrofon-Button). Waren die
Worker-Signale an Plain-Funktionen gehängt, lief der Slot DIRECT im
Worker-Thread — PySide6 Auto-Connection queued nur bei einem QObject-Empfänger
mit Haupt-Thread-Affinität. ``edit.setText()`` aus dem Worker-Thread riss den
Heap auf: der Daemon segvte in ``QLineEdit::paintEvent`` →
``QFontEngineFT::loadGlyphSet`` (Coredump 688858; Offscreen-Repro mit
bit-identischem Backtrace, reproduzierbar in Sekunden).

Der Test fährt den echten ``confirm.confirm_transcript``-Pfad mit gefaktem
Audio/STT (sys.modules-Injektion — die GUI-UMgebung hat kein
sounddevice/webrtcvad) und misst, auf welchem Thread ``QLineEdit.setText``
tatsächlich läuft. Läuft der Slot wieder im Worker-Thread, crasht dieser
Prozess (wie die Repro) oder die Thread-Identität schlägt fehl — beides rot.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOT = ROOT / "nixos/modules/specialized/ncc-assistant"
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

# Vor dem ersten QApplication: der Desktop-Session-Export (wayland;xcb) würde
# sonst ein echtes Fenster in den Compositor mapen.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    import PySide6  # noqa: F401

    _HAS_QT = True
except Exception:  # noqa: BLE001 — Gate-Umgebungen ohne PySide6 skippen still
    _HAS_QT = False

from voice import confirm  # noqa: E402  (stdlib-only; PySide6 lazy drin)


def _cfg() -> SimpleNamespace:
    return SimpleNamespace(
        confirm_enabled=True,
        confirm_timeout=5,
        confirm_on_timeout="send",
    )


@unittest.skipUnless(_HAS_QT, "PySide6 fehlt — Diktat-Threaden-Test übersprungen")
class DictationThreadTests(unittest.TestCase):
    def test_dictation_result_lands_on_main_thread(self):
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import (
            QApplication,
            QDialog,
            QLineEdit,
            QPushButton,
        )

        main_qt = QThread.currentThread()
        main_ident = threading.get_ident()

        def on_main() -> bool:
            return (
                QThread.currentThread() is main_qt
                or threading.get_ident() == main_ident
            )

        record_idents: list = []
        set_text_on_main: list = []
        real_set_text = QLineEdit.setText

        def spy_set_text(self, text):
            set_text_on_main.append(on_main())
            return real_set_text(self, text)

        def fake_record(cfg, stop_event=None):
            record_idents.append(threading.get_ident())
            # Echte Work-Phase, damit der Emit sicher AUS dem Worker-QThread
            # erfolgt — sonst wäre der Test gegen den Bug blind.
            for _ in range(20):
                if stop_event is not None and stop_event.is_set():
                    raise RuntimeError("Aufnahme gestoppt")
                time.sleep(0.01)
            return b"\x00\x00" * 1600

        def fake_transcribe(wav, cfg):
            return "Diktat-Ok"

        def fake_exec(self):
            mic = next(
                b for b in self.findChildren(QPushButton)
                if b.text().startswith("Mikrofon")
            )
            mic.click()  # → start_dictation (Haupt-Thread) → QThread startet
            edit = next(iter(self.findChildren(QLineEdit)))
            deadline = time.monotonic() + 15
            while (
                time.monotonic() < deadline
                and not edit.text().startswith("Diktat")
            ):
                QApplication.processEvents()
                time.sleep(0.005)
            send = next(
                b for b in self.findChildren(QPushButton)
                if b.text().startswith("Senden")
            )
            send.click()
            return 1  # QDialog.Accepted

        fake_audio = types.ModuleType("voice.audio")
        fake_audio.record_until_silence = fake_record
        fake_stt = types.ModuleType("voice.stt")
        fake_stt.transcribe = fake_transcribe

        with mock.patch.dict(
            sys.modules, {"voice.audio": fake_audio, "voice.stt": fake_stt}
        ), mock.patch.object(QLineEdit, "setText", spy_set_text), mock.patch.object(
            QDialog, "exec", fake_exec
        ):
            text, ok = confirm.confirm_transcript("Urtranskript", _cfg())

        # 1) Die Aufnahme lief wirklich außerhalb des Haupt-Threads —
        #    sonst hätte der Test gegen den Bug keine Force.
        self.assertTrue(record_idents, "Diktat-Aufnahme wurde nie gestartet")
        self.assertTrue(
            all(i != main_ident for i in record_idents),
            f"Aufnahme lief im Haupt-Thread: {record_idents}",
        )
        # 2) Das Diktat-Ergebnis erreichte das Feld und ging als Antwort raus.
        self.assertEqual((text, ok), ("Diktat-Ok", True))
        # 3) Kern der Regression: setText lief ausschließlich im Haupt-Thread.
        self.assertTrue(set_text_on_main, "QLineEdit.setText wurde nie aufgerufen")
        self.assertTrue(
            all(set_text_on_main),
            "setText lief außerhalb des Haupt-Threads — der Plain-Funktions-"
            "Slot-Pitfall (Direct-Connection im Worker-QThread) ist zurück!",
        )

        # Rest-Lauf des Worker-QThread abwarten, damit kein hängender Thread
        # in Folgetests geht.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and threading.active_count() > 2:
            QApplication.processEvents()
            time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()