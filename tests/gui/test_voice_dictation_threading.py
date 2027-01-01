"""Voice-Diktat — Threaden-Regression (Live-SEGV) + Diktat-UX (Owner 2027-01-01).

1) Threaden (Daemon-Coredump 688858): der Confirm-Popup diktiert über einen
   QThread. Waren die Worker-Signale an Plain-Funktionen gehängt, lief der
   Slot im Sender-Thread — PySide6 Auto-Connection queued nur bei einem
   QObject-Empfänger mit Haupt-Thread-Affinität. GUI-Mutation aus dem
   Worker-Thread riss den Heap auf: SIGSEGV in ``QLineEdit::paintEvent`` →
   ``QFontEngineFT::loadGlyphSet`` (Offscreen-Repro mit bit-identischem
   Backtrace, in Sekunden reproduzierbar).

2) Diktat-UX (Owner, 2027-01-01): das Diktat ADDET sich an die Cursor-
   Position — der alte Text darf nie verschwinden. Der Mikro-Button hat zwei
   Modi: Klick (Press < 0.4 s) = bis zur Stille aufnehmen (wie bisher);
   gedrückt halten = Loslassen beendet die Aufnahme (Push-to-Talk).

Die Tests fahren den echten ``confirm.confirm_transcript``-Pfad mit
gefaktem Audio/STT (sys.modules-Injektion — die GUI-UMgebung hat kein
sounddevice/webrtcvad) und messen: Thread-Identität von Aufnahme und
``QLineEdit.insert``, Append-Verhalten und Hold-to-Talk-Stop.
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


def _fake_audio_stt(record_idents: list, frames_budget: int, returned_after: list):
    """Fake record_until_silence/transcribe mit realistischen Stop-Semantik.

    Bildet ``audio.record_until_silence`` nach: bricht bei ``stop_event`` in
    der nächsten Frame-Grenze ab und gibt den eingesammelten Ton zurück
    (RuntimeError nur ohne jeden Ton) — so kann Hold-to-Talk den echten
    Stop-Pfad des Workers durchlaufen.
    """

    def fake_record(cfg, stop_event=None):
        record_idents.append(threading.get_ident())
        frames: list = []
        for _ in range(frames_budget):  # frames_budget × 10 ms
            if stop_event is not None and stop_event.is_set():
                break
            frames.append(b"\x00\x00" * 480)
            time.sleep(0.01)
        returned_after.append(time.monotonic())
        if not frames:
            raise RuntimeError("Keine Sprache erkannt (Timeout)")
        return b"RIFFfake" + b"".join(frames)

    fake_audio = types.ModuleType("voice.audio")
    fake_audio.record_until_silence = fake_record
    fake_stt = types.ModuleType("voice.stt")
    fake_stt.transcribe = lambda wav, cfg: "Diktat-Ok"
    return fake_audio, fake_stt


@unittest.skipUnless(_HAS_QT, "PySide6 fehlt — Diktat-Test übersprungen")
class DictationTests(unittest.TestCase):
    FRAMES_BUDGET = 400  # 400 × 10 ms = 4 s volles Aufnahme-Budget

    def _run_dialog(self, drive) -> tuple:
        """_qt_confirm mit Fake-audio/stt + anpassbarem exec-Ablauf fahren.

        ``drive(dlg, record_idents)`` steuert das Popup (Button-Interaktion,
        Warten, Senden). Prüft nachher die gemeinsamen Garantien beider
        Pfade: Aufnahme off-main, GUI-Mutation main-only, Diktat appended.
        """
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import QApplication, QDialog, QLineEdit

        main_qt = QThread.currentThread()
        main_ident = threading.get_ident()
        insert_on_main: list = []
        real_insert = QLineEdit.insert

        def spy_insert(self, text):
            insert_on_main.append(
                QThread.currentThread() is main_qt
                or threading.get_ident() == main_ident
            )
            return real_insert(self, text)

        record_idents: list = []
        returned_after: list = []
        fake_audio, fake_stt = _fake_audio_stt(
            record_idents, self.FRAMES_BUDGET, returned_after
        )

        def fake_exec(self):
            drive(self, record_idents)

        with mock.patch.dict(
            sys.modules, {"voice.audio": fake_audio, "voice.stt": fake_stt}
        ), mock.patch.object(QLineEdit, "insert", spy_insert), mock.patch.object(
            QDialog, "exec", fake_exec
        ):
            outcome = confirm.confirm_transcript("Urtranskript", _cfg())

        # 1) Die Aufnahme lief wirklich außerhalb des Haupt-Threads.
        self.assertTrue(record_idents, "Diktat-Aufnahme wurde nie gestartet")
        self.assertTrue(
            all(i != main_ident for i in record_idents),
            f"Aufnahme lief im Haupt-Thread: {record_idents}",
        )
        # 2) Das Diktat-Ergebnis wurde über den Haupt-Thread eingefügt.
        self.assertTrue(insert_on_main, "QLineEdit.insert nie aufgerufen")
        self.assertTrue(
            all(insert_on_main),
            "insert lief außerhalb des Haupt-Threads — der Plain-"
            "Funktions-Slot-Pitfall (Direct-Connection im Sender-Thread) ist zurück!",
        )
        # 3) Owner-Regel: alter Text bleibt, Diktat addet sich an der
        #    Cursor-Position (Ende, mit Leerzeichen davor).
        self.assertEqual(outcome, ("Urtranskript Diktat-Ok", True))

        # Rest-Lauf des Worker-QThread abwarten, damit kein hängender Thread
        # in Folgetests geht.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and threading.active_count() > 2:
            QApplication.processEvents()
            time.sleep(0.01)
        return record_idents, returned_after

    @staticmethod
    def _find(dlg, cls, prefix: str):
        return next(obj for obj in dlg.findChildren(cls) if obj.text().startswith(prefix))

    def _pump(self, seconds: float) -> None:
        from PySide6.QtWidgets import QApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.005)

    def _wait_for_result(self, dlg) -> None:
        from PySide6.QtWidgets import QLineEdit

        edit = next(iter(dlg.findChildren(QLineEdit)))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and "Diktat-Ok" not in edit.text():
            self._pump(0.005)

    def test_click_records_until_result_and_appends(self):
        """Klick (Press < 0.4 s) = wie bisher: Aufnahme läuft bis zum Ergebnis."""
        from PySide6.QtWidgets import QPushButton

        def drive(dlg, record_idents):
            drive.clicked_at = time.monotonic()
            self._find(dlg, QPushButton, "Mikrofon").click()  # Press+Release schnell
            self._wait_for_result(dlg)
            self._find(dlg, QPushButton, "Senden").click()

        record_idents, returned_after = self._run_dialog(drive)
        # Klick-Modus: kein früher Stop — der Ton lief bis zum Ende des
        # Fake-Budgets (4 s ab Klick), nicht wie beim Halten (~1 s) ab.
        # (Relativ gemessen: time.monotonic() ist absolut — ein Vergleich
        # gegen 3.0 wäre immer wahr.)
        self.assertEqual(len(record_idents), 1)
        self.assertGreater(returned_after[0] - drive.clicked_at, 3.0)

    def test_hold_to_talk_stops_on_release(self):
        """Halten ≥ 0.4 s: Loslassen beendet die Aufnahme; Ton wird transkribiert."""
        from PySide6.QtWidgets import QPushButton

        def drive(dlg, record_idents):
            mic = self._find(dlg, QPushButton, "Mikrofon")
            drive.started = time.monotonic()
            mic.pressed.emit()  # gedrückt halten …
            self._pump(0.9)
            mic.pressed.emit()  # zweiter Press während aktiv → ignoriert
            self._pump(0.05)
            mic.released.emit()  # loslassen → Aufnahme endet, Ton bleibt
            self._wait_for_result(dlg)
            drive.elapsed = time.monotonic() - drive.started
            self._find(dlg, QPushButton, "Senden").click()

        record_idents, returned_after = self._run_dialog(drive)
        # Ein einziger Aufnahme-Lauf — der zweite Press wurde ignoriert.
        self.assertEqual(len(record_idents), 1)
        # Der Loslassen-Stop griff: Ergebnis kam bei ~1 s (Loslassen nach
        # ~0.95 s + STT), nicht erst nach dem vollen 4-s-Budget.
        self.assertLess(returned_after[0] - drive.started, 2.5)
        self.assertLess(drive.elapsed, 2.5)


if __name__ == "__main__":
    unittest.main()