"""Virtueller Chat-Feed — die Verträge, die den alten O(n)-Feed ersetzen.

Owner (2027-01-01): „rendern dann initial nur der letzten 20 … wie würden es
Profis machen?" → echte Virtualisierung. Gemessen wird hier das, was den
alten Feed teuer machte und was ein virtueller Scroller halten muss:

* **Widgets nur für Sichtbares.** 5000 Zeilen dürfen nicht 5000 Widgets
  kosten — der alte Weg endete im OOM-Killer.
* **Die Nachmessung weicht der Nutzerbewegung.** Sie läuft synchron im
  GUI-Thread und kostete ohne Pause pro Wheel-Schritt 113 ms statt 2,4 ms.
* **Scrollbalken deckt das ganze Transcript ab,** obwohl fast nichts gebaut
  ist (Höhen-Schätzung trägt, Nachmessung korrigiert).
* **Recycling beim Scrollen:** Zeilen, die raus sind, lose ihren Widget.
* **Anker stabilization:** die Nachmessung darf den Blick nicht mitspringen
  lassen.
* **Streaming** (``update_row``) bleibt O(1) in der Zeilenzahl.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOT = ROOT / "nixos/modules/specialized/ncc-assistant"
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QLabel

    _HAS_QT = True
except Exception:  # noqa: BLE001 — Gate-Umgebungen ohne PySide6 skippen still
    _HAS_QT = False

if _HAS_QT:
    from window.feed_view import (  # noqa: E402
        FeedRow,
        FeedView,
        HeightCache,
        KIND_BUBBLE,
        KIND_THINKING,
        KIND_TOOL,
    )

N_ROWS = 5000


def _factory(row: FeedRow, idx: int):
    text = str(row.payload.get("text") or "")
    label = QLabel(text or row.kind)
    label.setWordWrap(True)
    label.resize(600, 40)
    return label


def _rows(n: int, *, long: bool = False) -> list[FeedRow]:
    body = ("ein Satz mit genug Text, damit Umbruch und Höhe zählen. " * (6 if long else 1))
    out = []
    for i in range(n):
        kind = KIND_TOOL if i % 17 == 0 else KIND_BUBBLE
        out.append(
            FeedRow(kind, {"text": f"{body}[{i}]", "role": "Assistant" if i % 2 else "You"})
        )
    return out


@unittest.skipUnless(_HAS_QT, "PySide6 nicht verfügbar")
class FeedVirtualizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="ncc-feed-")
        self.addCleanup(self._tmp.cleanup)
        self.view = FeedView(_factory, cache=HeightCache(Path(self._tmp.name) / "h.json"))
        self.view.resize(900, 700)
        self.view.show()
        for _ in range(3):
            self.app.processEvents()

    def _pump(self, seconds: float = 0.2) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)

    def test_only_visible_rows_exist_as_widgets(self):
        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        built = len(self.view._widgets)
        self.assertLess(built, 60, f"{built} Widgets für 5000 Zeilen gebaut")
        self.assertEqual(self.view.row_count(), N_ROWS)

    def test_scrollbar_covers_the_whole_transcript(self):
        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        bar = self.view.verticalScrollBar()
        self.assertGreater(bar.maximum(), 50_000, "Scrollbalken deckt das Transcript nicht ab")

    def test_visible_band_covers_the_whole_viewport(self):
        """Regression: die Sichtbarkeits-Suche muss die ERSTE Zeile liefern.

        Zählte sie die letzte Zeile mit ``y < bottom``, würde nur ein Band am
        unteren Rand gebaut und der obere Viewport bliebe leer.
        """
        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        height = self.view.viewport().height()
        covered = 0
        for widget in self.view._widgets.values():
            geo = widget.geometry()
            covered += geo.height()
            self.assertGreater(geo.top(), -geo.height() * 2, "Widget weit außerhalb")
        self.assertGreaterEqual(covered, height, "Viewport nicht gefüllt")
        tops = sorted(w.geometry().top() for w in self.view._widgets.values())
        self.assertLess(tops[0], height, "kein Widget im oberen Viewport")
        self.assertGreater(tops[-1], 0, "kein Widget im unteren Viewport")

    def test_viewport_is_filled_while_measuring(self):
        """Regression: die Nachmessung darf den Feed nicht leer fressen.

        Der erste Entwurf schob den Sichtbarkeits-Refresh über einen Null-Timer.
        Der dauerlaufende Nachmess-Timer hat ihn verhungern lassen — gemessen
        blieb der Viewport ~5 s lang komplett leer, mitten in der Nachmessung.
        """
        self.view.set_rows(_rows(N_ROWS, long=True))
        self.assertTrue(self.view._measuring, "Nachmessung läuft nicht")
        self.assertGreater(len(self.view._widgets), 0, "kein Widget während der Nachmessung")
        height = self.view.viewport().height()
        covered = sum(w.geometry().height() for w in self.view._widgets.values())
        self.assertGreaterEqual(covered, height, "Viewport während der Nachmessung leer")

    def test_widgets_move_even_when_the_band_stays_the_same(self):
        """Regression: Scrollen muss sichtbar scrollen.

        Der Band-Cache hat Bauen und Umpositionieren am gleichen Maßstab
        festgemacht. Bei hohen Zeilen bleibt das Zeilenband über mehrere Kerben
        identisch — dann wurde auch das Umpositionieren übersprungen und der
        Feed stand still, obwohl der Scrollbalken lief.
        """
        rows = [FeedRow(KIND_BUBBLE, {"text": f"Zeile {i} " + "wort " * 40,
                                      "role": "Assistant"})
                for i in range(400)]
        self.view.set_rows(rows)
        self._pump()
        bar = self.view.verticalScrollBar()
        bar.setValue(2_000)
        self._pump()

        widget = self.view.widget_for(self.view._visible_range()[0])
        self.assertIsNotNone(widget)
        before_band = self.view._current_band()
        before_top = widget.geometry().top()
        offset_before = bar.value()

        # Klein genug, dass das Zeilenband unverändert bleibt.
        bar.setValue(offset_before + 5)
        self._pump()
        self.assertEqual(self.view._current_band(), before_band,
                         "Test greift nicht mehr — das Band hat sich bewegt")
        self.assertNotEqual(widget.geometry().top(), before_top,
                            "Widget hat sich nicht bewegt — der Feed steht still")
        self.assertEqual(widget.geometry().top(),
                         self.view._y_of(self.view._visible_range()[0]) - bar.value())

    def test_every_built_widget_sits_at_its_row_position(self):
        """Invariante nach jedem Schritt: Widget-y = Zeilenposition − Offset."""
        self.view.set_rows(_rows(800, long=True))
        bar = self.view.verticalScrollBar()
        for step in range(12):
            bar.setValue(step * 37)
            self._pump(0.05)
            offset = bar.value()
            for idx, widget in self.view._widgets.items():
                self.assertEqual(
                    widget.geometry().top(),
                    self.view._y_of(idx) - offset,
                    f"Zeile {idx} sitzt bei {widget.geometry().top()}, "
                    f"sollte {self.view._y_of(idx) - offset} sein",
                )

    def test_scrolling_back_reuses_the_built_widget(self):
        """Zurückscrollen darf nicht neu bauen — das war der teuerste Teil.

        Gemessen kostete ein frischer Zeilenbau ~6,5 ms; der Median pro
        Wheel-Schritt fiel von 19,7 ms auf 4,9 ms, als Zeilen im Puff blieben.
        """
        from window.feed_view import _RECYCLE_LIMIT

        self.view.set_rows(_rows(300, long=True))
        self._pump()
        seen = {i: id(w) for i, w in self.view._widgets.items()}
        self.assertTrue(seen, "nichts gebaut")

        bar = self.view.verticalScrollBar()
        # Weit genug, um die alten Zeilen aus dem Bild zu werfen — aber enger
        # als der Puff, sonst sind sie längst verdrängt und die Frage
        # „wiederverwendet oder neu gebaut" stellt sich nicht.
        for _ in range(20):
            bar.setValue(bar.value() + 150)
            self.app.processEvents()
        self.assertLessEqual(len(self.view._recycled), _RECYCLE_LIMIT)
        self.assertTrue(self.view._recycled, "nichts in den Puff gelegt")
        self.assertFalse(set(seen) & set(self.view._widgets),
                         "Zeilen weit draußen stehen noch als Widgets")

        for _ in range(20):
            bar.setValue(bar.value() - 150)
            self.app.processEvents()
        reused = sum(1 for i, widget in self.view._widgets.items()
                     if seen.get(i) == id(widget))
        self.assertGreater(reused, 0, "zurückgekommene Zeilen wurden neu gebaut")

    def test_the_recycle_pool_stays_bounded(self):
        from window.feed_view import _RECYCLE_LIMIT

        self.view.set_rows(_rows(N_ROWS, long=True))
        bar = self.view.verticalScrollBar()
        for step in range(40):
            bar.setValue(step * 2000)
            self.app.processEvents()
        self.assertLessEqual(len(self.view._recycled), _RECYCLE_LIMIT,
                             "der Puff wächst unbegrenzt")

    def test_scrolling_recycles_widgets(self):
        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        first_ids = {id(w) for w in self.view._widgets.values()}
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum() // 2)
        self._pump()
        self.assertLess(len(self.view._widgets), 60)
        overlap = first_ids & {id(w) for w in self.view._widgets.values()}
        self.assertEqual(overlap, set(), "Zeilen oben existieren noch als Widgets")

    def test_jumping_to_the_end_builds_only_the_tail(self):
        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._pump()
        self.assertLess(len(self.view._widgets), 60)
        self.assertTrue(all(i > N_ROWS - 80 for i in self.view._widgets),
                        sorted(self.view._widgets)[:5])

    def test_background_measurement_keeps_the_anchor(self):
        """Nachmessung korrigiert Höhen — der Blick darf trotzdem nicht springen."""
        self.view.set_rows(_rows(600, long=True))
        # Nachmessung selbst steuern: der Idle-Timer würde sie sonst schon
        # während des Pumpens durchlaufen und der Test wäre nicht deterministisch.
        self.view._measure_timer.stop()
        self.view._measuring = True
        self.view._measure_from = 0
        self._pump()
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        self._pump()
        anchor, _ = self.view._visible_range()
        heights_before = [r.height for r in self.view.rows()]

        guard = 0
        while self.view._measuring and guard < 800:
            self.view._measure_chunk()
            guard += 1
        self.assertFalse(self.view._measuring)

        changed = sum(1 for a, b in zip(heights_before, (r.height for r in self.view.rows())) if a != b)
        self.assertGreater(changed, 0, "Nachmessung hat keine Höhe korrigiert")
        # Verankert heißt: die Ankerzeile liegt weiterhin unter der Oberkante.
        self.assertLess(abs(bar.value() - self.view._y_of(anchor)), 240,
                        f"Ankerzeile gesprungen ({bar.value()} vs {self.view._y_of(anchor)})")

    def test_streaming_append_stays_cheap(self):
        self.view.set_rows(_rows(400))
        self._pump()
        t = time.perf_counter()
        for i in range(200):
            self.view.append_row(KIND_BUBBLE, {"text": f"stream {i}", "role": "Assistant"})
            self.view.update_row(self.view.row_count() - 1, payload={"text": f"stream {i} ++"})
        dt = time.perf_counter() - t
        self.assertLess(dt, 2.0, f"200 Streaming-Updates brauchten {dt:.2f}s")
        self.assertEqual(self.view.row_count(), 600)

    def test_height_cache_is_reused_on_reopen(self):
        self.view.set_rows(_rows(300, long=True))
        self._pump(0.6)
        self.view._cache.flush()
        heights = {r.key: r.height for r in self.view.rows() if r.height > 0}
        self.assertTrue(heights, "nichts nachgemessen/cachiert")

        second = FeedView(_factory, cache=HeightCache(Path(self._tmp.name) / "h.json"))
        second.resize(900, 700)
        second.show()
        second.set_rows(_rows(300, long=True))
        reused = sum(1 for r in second.rows() if r.height > 0)
        self.assertGreater(reused, 0, "zweiter Lauf nutzte den Cache nicht")

    def _move(self, value: int) -> None:
        """Scrollbewegung wie sie Rad, Ziehen und Tastatur auslösen."""
        self.view.verticalScrollBar().setValue(value)
        self.app.processEvents()

    def test_scrolling_pauses_the_background_measurement(self):
        """Regression: Nachmessung und Scrollen teilen sich einen Thread.

        Gemessen an einer 5145-Zeilen-Session: pro Wheel-Schritt 113 ms, wenn
        der Nachmess-Tick lief, und 2,4 ms, wenn er pausierte.
        """
        from window.feed_view import MEASURE_CHUNK, MEASURE_SCROLL_REST_MS

        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        self.assertTrue(self.view._measuring, "Nachmessung läuft nicht")
        before = self.view._measure_from

        for step in range(10):
            self._move(step * 60)
        self.assertFalse(
            self.view._measure_timer.isActive(),
            "Nachmessung lief während der Bewegung weiter",
        )
        self.assertLess(self.view._measure_from - before, MEASURE_CHUNK * 3,
                        "Nachmessung ist während des Scrollens weitergelaufen")

    def test_measurement_resumes_once_scrolling_stops(self):
        """Die Pause darf kein Ende sein — sonst bleiben Schätzungen stehen."""
        from window.feed_view import MEASURE_SCROLL_REST_MS

        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        for step in range(5):
            self._move(step * 60)
        self.assertFalse(self.view._measure_timer.isActive())

        self._pump(MEASURE_SCROLL_REST_MS / 1000.0 + 0.3)
        self.assertTrue(self.view._measuring, "Nachmessung wurde beendet")
        self.assertTrue(self.view._measure_timer.isActive(), "Nachmessung lief nicht wieder an")
        self._pump(0.3)
        self.assertGreater(self.view._measure_from, 0, "kein Fortschritt nach der Pause")

    def _wheel(self, delta: int, *, shift: bool = False):
        """Ein Wheel-Event, direkt an den Feed — die Strecke zählt."""
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent

        mods = (Qt.KeyboardModifier.ShiftModifier if shift
                else Qt.KeyboardModifier.NoModifier)
        pos = QPointF(10, 10)
        point = QPoint(10, 10)
        steps = QPoint(0, delta)
        return QWheelEvent(pos, point, steps, steps, Qt.MouseButton.NoButton,
                           mods, Qt.ScrollPhase.NoScrollPhase, False)

    def test_a_wheel_notch_moves_by_the_configured_step(self):
        """Die Geschwindigkeit ist eine Einstellung, keine Qt-Festgröße."""
        self.view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        bar = self.view.verticalScrollBar()
        bar.setValue(500)

        self.view.set_scroll_step(300)
        self.view.wheelEvent(self._wheel(-120))
        self.assertEqual(bar.value(), 800, "eine Kerbe lief nicht 300 px")

        self.view.set_scroll_step(60)
        self.view.wheelEvent(self._wheel(120))
        self.assertEqual(bar.value(), 740, "rad hoch lief nicht 60 px zurück")

    def test_message_anchors_keep_a_turn_together(self):
        """Denk-Block und Tool-Spuren gehören zur Nachricht ihrer Antwort."""
        rows = [
            FeedRow(KIND_BUBBLE, {"role": "You", "text": "frage eins"}),
            FeedRow(KIND_THINKING, {"text": "denke"}),
            FeedRow(KIND_TOOL, {"name": "read_file", "result": "x"}),
            FeedRow(KIND_BUBBLE, {"role": "Assistant", "text": "antwort eins"}),
            FeedRow(KIND_BUBBLE, {"role": "You", "text": "frage zwei"}),
        ]
        self.view.set_rows(rows)
        self._pump()
        self.assertEqual(self.view.message_anchors(), [0, 1, 4])

    def test_shift_wheel_jumps_message_by_message(self):
        """Owner: Shift + Mausrad springt nachrichtenweise, nicht zeilenweise."""
        rows = []
        for i in range(30):
            rows.append(FeedRow(KIND_BUBBLE, {"role": "You", "text": f"frage {i} "
                                                                  + "wort " * 40}))
            rows.append(FeedRow(KIND_THINKING, {"text": f"denke {i} " + "wort " * 40}))
            rows.append(FeedRow(KIND_TOOL, {"name": "read_file", "result": "x" * 200}))
            rows.append(FeedRow(KIND_BUBBLE, {"role": "Assistant",
                                              "text": f"antwort {i} " + "wort " * 40}))
        self.view.set_rows(rows)
        self._pump()
        bar = self.view.verticalScrollBar()
        anchors = self.view.message_anchors()
        self.assertEqual(len(anchors), 60, f"{len(anchors)} Nachrichten erwartet")
        bar.setValue(0)

        seen = []
        for _ in range(5):
            self.view.wheelEvent(self._wheel(-120, shift=True))
            self.app.processEvents()
            seen.append(bar.value())
        self.assertEqual(len(set(seen)), len(seen), "Kerbe sprang nicht weiters")
        self.assertEqual(seen[0], self.view._y_of(anchors[1]),
                         "erster Sprung landete nicht auf der zweiten Nachricht")

        for _ in range(5):
            self.view.wheelEvent(self._wheel(120, shift=True))
            self.app.processEvents()
        self.assertEqual(bar.value(), 0, "zurück kam der Feed nicht an den Anfang")

    def test_scrolling_shows_placeholders_before_the_real_widgets(self):
        """Während der Bewegung kommt der billige Vertreter zuerst.

        Ein echtes Zeilen-Widget kostet ~4 ms, ein QLabel 0,4 ms. Solange der
        Nutzer scrollt, sollen hereinkommende Zeilen nicht jedes Mal einen
        Markdown-Block bauen — und danach wieder scharf werden.
        """
        from window.feed_view import MEASURE_SCROLL_REST_MS

        real = []

        def factory(row, idx):
            real.append(idx)
            return _factory(row, idx)

        view = FeedView(
            factory,
            cache=HeightCache(Path(self._tmp.name) / "h2.json"),
            placeholder=lambda row, idx: _factory(row, idx),
        )
        view.resize(900, 700)
        view.show()
        self.addCleanup(view.deleteLater)
        view.set_rows(_rows(N_ROWS, long=True))
        self._pump()
        self.assertFalse(
            [w for w in view._widgets.values() if view._is_placeholder(w)],
            "im Stillstand steht schon ein Platzhalter im Bild",
        )

        bar = view.verticalScrollBar()
        for _ in range(8):
            bar.setValue(bar.value() + 120)
            self.app.processEvents()
        placeholders = [w for w in view._widgets.values() if view._is_placeholder(w)]
        self.assertTrue(placeholders, "während des Scrollens wurde nichts vertreten")

        self._pump(MEASURE_SCROLL_REST_MS / 1000.0 + 0.6)
        leftovers = [w for w in view._widgets.values() if view._is_placeholder(w)]
        self.assertLess(len(leftovers), len(placeholders),
                        "Platzhalter wurden nie scharfgestellt")

    def test_empty_view_has_no_scroll_range(self):
        self.view.set_rows([])
        self._pump()
        self.assertEqual(self.view.verticalScrollBar().maximum(), 0)
        self.assertEqual(len(self.view._widgets), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)