"""Virtueller Chat-Feed (Owner, 2027-01-01: „echte Virtualisierung").

Warum
-----
Der Chat-Feed legte jede Nachricht als Live-Widget in ein ``QVBoxLayout``: eine
5145-Nachrichten-Session (15,7 MB) bedeutete 5145 ``Bubble``-Widgets, davon
Tausende ``QTextBrowser`` mit eigenem Document und Viewport. Gemessen endete
der Lauf damit im OOM-Killer (SIGKILL, Exit 137), und das Öffnen dauerte
Minuten. Der Pfad war zusätzlich superlinear: ``_add_bubble`` zählte den
ganzen Feed (``_refresh_landing``) und plante pro Bubble einen Scroll-Timer.

Was
---
``FeedView`` ist ein ``QAbstractScrollArea``-Scroller, der nur die Zeilen im
Viewport (+ Overscan) als Widgets instanziert und alle anderen auf ihre
gecachte Höhe schrumpft. Der Scrollbalken deckt das ganze Transcript ab,
obwohl nur ~20 Widgets existieren. Die bestehenden Widget-Klassen (``Bubble``,
``ToolTraceWidget``, ``AskWidget``, ``ThinkingBlock``) bleiben unverändert —
sie sind interaktiv (Kontextmenü, Chips, Aufklappen), und ein reines
Paint-Delegate könnte das nicht tragen.

Höhen
-----
Ein virtueller Scroller braucht die Gesamthöhe, bevor eine Zeile sichtbar
war. Deshalb sofort eine billige Schätzung (Schriftmaße + Zeilenumbruch),
danach im Hintergrund in Brocken nachmessen (ein geteiltes ``QTextDocument`` —
deutlich billiger als ein Widget). Nachgemessen wird mit verankerter
Ankerzeile, damit der Blick beim Korrigieren nicht mitspringt. Gebaute
Widgets schlagen die Schätzung: ihre ``sizeHint`` ist die Wahrheit.
Nachgemessene Höhen liegen in einer begrenzten Cache-Datei unter
``~/.config/ncc-assistant/``, damit das Wieder-Öffnen instant ist.

Positionen laufen über eine Präfix-Summe (``_offsets``): Zeilennposition und
Sichtbarkeitsbereich sind O(1) bzw. O(log n), auch bei 5000 Zeilen.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from itertools import accumulate
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QTextDocument
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QWidget

KIND_BUBBLE = "bubble"
KIND_THINKING = "thinking"
KIND_TOOL = "tool"
KIND_ASK = "ask"
#: Ein Arbeitsgang: Denken und Tool-Spuren zwischen zwei Antworten, als eine
#: zugeklappte Zeile gefasst (``StepGroupWidget``).
KIND_GROUP = "group"
#: Zeilen eines Arbeitsgangs, ab denen er zusammengefasst wird.
GROUP_MIN_ROWS = 3

#: Zeilen außerhalb des Viewports, die trotzdem schon gebaut werden.
OVERSCAN = 4
#: Hoechstzahl Zeilen pro Idle-Tick der Nachmessung.
MEASURE_CHUNK = 120
#: Zeitbudget pro Tick (ms). Reicht die Zeit vor der Brockengroesse aus, bleibt
#: der Tick darunter — sonst blockiert ein Tick laenger, als ein Scroll-Schritt
#: dauert (gemessen: 120 Zeilen Markdown kosteten bis zu 350 ms).
MEASURE_BUDGET_MS = 6.0
#: Ruhepause nach der letzten Nutzer-Scrollbewegung (ms), bevor nachgemessen
#: wird. Waehrend gescrollt wird bleibt der Thread dem Feed gewidmet.
MEASURE_SCROLL_REST_MS = 250
#: Abstand zwischen den Zeilen (px) —gleicher Wert wie im alten Feed-Layout.
ROW_SPACING = 8
#: Innere Horizontalmarge pro Zeile, die der Text nicht claimen darf.
TEXT_INSET = 24
#: Groesse des Datei-Caches. Eine grosse Session (5145 Zeilen) passt sonst
#: nicht hinein und wird beim Wieder-Oeffnen erneut voll nachgemessen.
_CACHE_LIMIT = 20000
#: Widget-Eigenschaft, ueber die ein Layout-Event wieder zu seiner Zeile
#: findet — ohne Suche durch alle gebauten Widgets.
_FEED_INDEX_PROPERTY = "_nccFeedRowIndex"
#: Widget-Eigenschaft, die einen Platzhalter markiert: er darf weder die
#: Zeilenhöhe bestimmen noch gemessen oder in den Puff wandern.
_PLACEHOLDER_PROPERTY = "_nccFeedPlaceholder"
#: Zeichen eines Platzhalters. Gemessen kostete eine echte Chat-Zeile ~4 ms
#: (Bubble 3,97, Denk-Block 4,28, Tool-Spur 3,91), ein ``QLabel`` 0,42 ms.
#: Pro Radkerbe kommen 2-3 Zeilen ins Bild — 12 ms gegen 1,3 ms. Der volle
#: Text würde den Umbruch des Platzhalters selbst teuer; gelesen wird in der
#: Ruhepause, wenn der Feed wieder scharf stellt.
_PLACEHOLDER_CHARS = 600
#: Platzhalter pro Tick, wenn der Feed wieder scharf stellt.
UPGRADE_PER_TICK = 3
#: Pixel pro Mausrad-Kerbe, solange der Nutzer nichts anderes eingestellt
#: hat. Qt bewegt von selbst 120 px — der Wert ist der alte Standard, die
#: Geschwindigkeit lässt sich per ``set_scroll_step`` ändern.
SCROLL_STEP_DEFAULT = 120
#: Eine Mausrad-Kerbe ist 120 Achtelgrad; trackpads schicken kleinere Beträge.
WHEEL_NOTCH = 120
#: Gebaute Zeilen, die aus dem Bild gerutscht sind, bleiben bestehen und
#: werden beim Zurückscrollen wieder eingeblendet. Gemessen kostete ein
#: frischer Zeilenbau ~6,5 ms (``setParent`` 2 ms, QTextBrowser-Konstruktion,
#: ``show``, Polish) — bei 120 px pro Radkerbe baute der Feed 2-3 davon an.
#: Rückgabe derselben Zeile aus dem Puff kostet nichts, der Inhalt ist schon
#: gesetzt; der Schlüssel ist der Zeileninhalt, nicht die Position.
_RECYCLE_LIMIT = 120


def _height_cache_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    path = base / "ncc-assistant" / "height-cache.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _row_key(kind: str, payload: dict[str, Any]) -> str:
    """Stabiler Schlüssel für den Höhen-Cache — nach Inhalt, nicht nach Position."""
    parts: list[str] = []
    for key in ("text", "result", "name"):
        val = payload.get(key)
        if isinstance(val, str):
            parts.append(val)
    if not parts:
        parts.append(json.dumps(payload, sort_keys=True, default=str)[:400])
    digest = hashlib.sha1("".join(parts).encode("utf-8", "replace")).hexdigest()[:16]
    return f"{kind}:{digest}"


@dataclass
class FeedRow:
    """Eine Feed-Zeile: Typ, Payload, gecachte Höhe."""

    kind: str
    payload: dict[str, Any] = field(default_factory=dict)
    height: int = 0
    key: str = ""
    #: False = ``height`` ist nur geschätzt. Nachgemessene Zeilen (auch aus dem
    #: Cache) dürfen nicht noch einmal einzeln nachgemessen werden.
    measured: bool = False

    def __post_init__(self) -> None:
        if not self.key:
            self.key = _row_key(self.kind, self.payload)


class HeightCache:
    """Begrenzte Datei-Cache für nachgemessene Zeilenhöhen."""

    def __init__(self, path: Path | None = None, limit: int = _CACHE_LIMIT) -> None:
        self.path = path or _height_cache_path()
        self.limit = limit
        self._data: dict[str, int] = {}
        self._dirty = False
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = {str(k): int(v) for k, v in raw.items() if int(v) > 0}
        except (OSError, ValueError, TypeError):
            self._data = {}

    def get(self, key: str) -> int:
        return int(self._data.get(key) or 0)

    def put(self, key: str, height: int) -> None:
        if height <= 0 or self._data.get(key) == height:
            return
        self._data[key] = int(height)
        self._dirty = True
        overflow = len(self._data) - self.limit
        if overflow > 0:
            for old in list(self._data)[:overflow]:
                self._data.pop(old, None)

    def flush(self) -> None:
        if not self._dirty:
            return
        try:
            self.path.write_text(json.dumps(self._data), encoding="utf-8")
            self._dirty = False
        except OSError:
            pass


class FeedView(QAbstractScrollArea):
    """Virtueller Chat-Scroller: nur sichtbare Zeilen existieren als Widgets."""

    def __init__(
        self,
        factory: Callable[[FeedRow, int], QWidget | None],
        *,
        parent: QWidget | None = None,
        cache: HeightCache | None = None,
        updater: Callable[[FeedRow, QWidget, int], None] | None = None,
        placeholder: Callable[[FeedRow, int], QWidget | None] | None = None,
    ) -> None:
        """``factory(row, index)`` baut das Widget für eine Zeile.

        ``updater(row, widget, index)`` wird nur aufgerufen, wenn für die Zeile
        gerade ein Widget existiert — Streaming braucht In-place-Updates, ein
        neu gebauter ``QTextBrowser`` pro Token wäre teurer als der alte Feed.

        ``placeholder(row, index)`` baut den billigen Verteter einer Zeile, die
        während der Scrollbewegung ins Bild kommt. Solange gescrollt wird,
        kostet jede neue Zeile 0,42 ms statt 4 ms; in der Ruhepause stellt der
        Feed stückweise scharf. Ohne Platzhalter-Factory bleibt der Feed
        jederzeit scharf — dann zahlt Scrollen den vollen Bau.
        """
        super().__init__(parent)
        self._factory = factory
        self._updater = updater
        self._placeholder_factory = placeholder
        self._cache = cache if cache is not None else HeightCache()
        self._rows: list[FeedRow] = []
        self._widgets: dict[int, QWidget] = {}
        #: Zeileninhalt → bereits gebautes Widget (neueste zuletzt).
        self._recycled: dict[str, QWidget] = {}
        #: Zeilen, deren Widget auch außerhalb des Viewports bleibt. Live-Streams
        #: halten einen Widget-Verweis (Streaming-Bubble, Denk-Block, laufender
        #: Tool-Trace) und eine Frage-Karte muss anklickbar bleiben, auch wenn der
        #: Nutzer wegscrollt.
        self._pinned: set[int] = set()
        self._offsets: list[int] = [0]
        #: Ändert sich eine Zeilenhöhe, zählt dieser Wert hoch. Der
        #: Sichtbarkeits-Lauf vergleicht seinen eigenen Stand dagegen und läuft
        #: sonst nur, wenn sich wirklich etwas verschoben hat.
        self._epoch = 0
        self._band: tuple[int, int] | None = None
        self._band_epoch = -1
        #: Scroll-Offset beim letzten Umpositionieren — der zweite Maßstab.
        self._band_offset = -1
        self._offsets_dirty = False
        self._fm: QFontMetrics | None = None
        self._fm_width = 0
        # setTextWidth allein schaltet Umbruch an — ein QTextDocument hat kein
        # setTextOption (gemessen: AttributeError in PySide6 6.12).
        self._measure_doc = QTextDocument()
        self._measure_from = 0
        self._measuring = False

        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport().setAutoFillBackground(False)

        #: Pixel, die eine Mausrad-Kerbe weiterrückt. Overridebar über
        #: ``set_scroll_step`` — die Geschwindigkeit stellt der Nutzer ein.
        self._scroll_step = SCROLL_STEP_DEFAULT
        self._syncing = False
        self._sync_pending = False
        #: True, solange wir selbst scrollen (Anker-Restaurierung) — diese
        #: Bewegung darf die Nachmessung nicht pausieren.
        self._own_scroll = False
        self._measure_timer = QTimer(self)
        self._measure_timer.setInterval(30)
        self._measure_timer.timeout.connect(self._measure_chunk)
        self._scroll_rest = QTimer(self)
        self._scroll_rest.setSingleShot(True)
        self._scroll_rest.setInterval(MEASURE_SCROLL_REST_MS)
        self._scroll_rest.timeout.connect(self._after_scroll)
        self._upgrade_timer = QTimer(self)
        self._upgrade_timer.setInterval(30)
        self._upgrade_timer.timeout.connect(self._upgrade_tick)
        # Die Scrollbar ist der einzige Punkt, an dem ALLE Bewegungen
        # zusammenlaufen — Rad, Ziehen, Bild-rauf/runter, Sprung.
        self.verticalScrollBar().valueChanged.connect(self._on_scroll_value)

    # ------------------------------------------------------------------ Modell

    def row_count(self) -> int:
        return len(self._rows)

    def rows(self) -> list[FeedRow]:
        return self._rows

    def row_at(self, idx: int) -> FeedRow | None:
        if 0 <= idx < len(self._rows):
            return self._rows[idx]
        return None

    def clear(self) -> None:
        for widget in list(self._widgets.values()) + list(self._recycled.values()):
            widget.setParent(None)
            widget.deleteLater()
        self._widgets.clear()
        self._recycled.clear()
        self._rows.clear()
        self._pinned.clear()
        self._offsets = [0]
        self._epoch += 1
        self._band = None
        self._band_epoch = -1
        self._band_offset = -1
        self._measure_from = 0
        self._measuring = False
        self._measure_timer.stop()
        self._scroll_rest.stop()
        self._upgrade_timer.stop()
        self.verticalScrollBar().setValue(0)

    def set_rows(self, rows: list[FeedRow]) -> None:
        """Alles auf einmal (History-Replay)."""
        self.clear()
        self._rows.extend(rows)
        self._adopt_cached_heights()
        self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()
        self._start_measuring()

    def append_row(self, kind: str, payload: dict[str, Any]) -> int:
        idx = len(self._rows)
        self._rows.append(FeedRow(kind, payload))
        self._offsets.append(self._offsets[-1] + self._row_height(self._rows[-1]) + ROW_SPACING)
        self._epoch += 1
        self._update_range()
        self._schedule_layout()
        return idx

    def insert_row(self, idx: int, kind: str, payload: dict[str, Any]) -> int:
        self._rows.insert(idx, FeedRow(kind, payload))
        self._epoch += 1
        self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()
        return idx

    def update_row(self, idx: int, *, payload: dict[str, Any] | None = None) -> None:
        """Inhalt einer Zeile ändern (Streaming) — Höhe neu bestimmen."""
        row = self.row_at(idx)
        if row is None:
            return
        old_height = self._row_height(row)
        self._epoch += 1
        if payload is not None:
            row.payload = payload
        row.key = _row_key(row.kind, row.payload)
        # Neuer Inhalt — die alte Messung gilt nicht mehr.
        row.measured = False
        row.height = self._cache.get(row.key)
        new_height = self._row_height(row)
        widget = self._widgets.get(idx)
        if widget is not None and self._updater is not None:
            # In-place: das Widget existiert schon und zeigt den alten Stand.
            self._updater(row, widget, idx)
            widget.adjustSize()
        if idx == len(self._rows) - 1:
            # Streaming-Fastpath: nur das Ende verschiebt sich — eine Präfix-
            # Summe pro Token wäre bei 5000 Zeilen pro Token umsonst.
            self._offsets[-1] += new_height - old_height
        else:
            self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()

    def refresh_widget(self, idx: int) -> None:
        """Sichtbares Widget einer Zeile neu aufbauen (Zustand von außen)."""
        row = self.row_at(idx)
        widget = self._widgets.pop(idx, None)
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        if row is not None:
            self._ensure_widget(idx)
        # Ohne hochgezähltes Epoch würde der Band-Cache den Lauf überspringen
        # und das frisch gebaute Widget stünde ohne Geometrie im Viewport.
        self._epoch += 1
        self._schedule_layout()

    def splice_rows(self, start: int, delete: int, rows: list[FeedRow]) -> None:
        """Zeilenbereich ersetzen — einen Arbeitsgang zusammenfassen.

        Nur der betroffene Bereich, nicht das ganze Transcript: eine 14 000-Zeilen-
        Session pro gedrehtem Turn neu aufzubauen wäre umsonst, und Zeilen vor
        ``start`` behalten ihre Indizes — daran haengen gepinnte Karten.
        """
        if start < 0 or delete < 0 or start + delete > len(self._rows):
            return
        end = start + delete
        for idx in range(start, end):
            self._release(idx)
        self._rows[start:end] = list(rows)
        shift = len(rows) - delete
        if shift:
            kept: set[int] = set()
            for idx in self._pinned:
                if start <= idx < end:
                    continue
                kept.add(idx + shift if idx >= end else idx)
            self._pinned = kept
        self._band = None
        self._band_epoch = -1
        self._epoch += 1
        self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()

    def remove_last(self) -> bool:
        if not self._rows:
            return False
        self._release(len(self._rows) - 1)
        self._rows.pop()
        self._pinned.discard(len(self._rows))
        self._epoch += 1
        self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()
        return True

    # -------------------------------------------------------------- Pinned Live

    def pin(self, idx: int) -> None:
        """Widget dieser Zeile bleibt bestehen, auch wenn sie aus dem Blick ist."""
        if 0 <= idx < len(self._rows):
            self._pinned.add(idx)

    def unpin(self, idx: int) -> None:
        self._pinned.discard(idx)

    def is_pinned(self, idx: int) -> bool:
        return idx in self._pinned

    # --------------------------------------------------------------- Geometry

    def _metrics(self) -> QFontMetrics:
        width = self._measure_width()
        if self._fm is None or self._fm_width != width:
            self._fm = QFontMetrics(self.font())
            self._fm_width = width
        return self._fm

    def _measure_width(self) -> int:
        return max(200, self.viewport().width() - TEXT_INSET)

    def _row_height(self, row: FeedRow) -> int:
        if row.height > 0:
            return row.height
        cached = self._cache.get(row.key)
        if cached > 0:
            row.height = cached
            return cached
        row.height = self._estimate(row)
        return row.height

    def _adopt_cached_heights(self) -> None:
        """Nachgemessene Höhen aus dem Cache sofort übernehmen.

        Der Cache enthält gemessene Werte — deshalb gilt die Zeile ab hier als
        gemessen und muss nicht einzeln nachgemessen werden. Damit ist das
        Wieder-Öffnen ab der ersten Zeile exakt, nicht erst nach der Nachmessung.
        """
        for row in self._rows:
            cached = self._cache.get(row.key)
            if cached > 0:
                row.height = cached
                row.measured = True

    def _estimate(self, row: FeedRow) -> int:
        """Billige Schätzung, damit der Scrollbalken sofort trägt.

        Zeilenzahl aus der Zeichenzahl, nicht aus ``horizontalAdvance`` pro
        Absatz: gemessen 19 µs pro Aufruf, und die 125 000 Absätze einer
        großen Session kosteten 2,4 s — mehr, als der alte Feed pro Nachricht
        für den Widget-Bau brauchte. Die Schätzung liegt bei Faktor 0,7–1,3 am
        echten Text und wird von der Nachmessung ohnehin eingeholt.
        """
        if row.kind == KIND_TOOL:
            return 44
        if row.kind == KIND_GROUP:
            # Zugeklappt ist ein Arbeitsgang eine Kopfzeile — die Höhe seiner
            # Einzelzeilen steht erst fest, wenn er aufgeklappt wird.
            return 44
        if row.kind == KIND_THINKING:
            return 60
        if row.kind == KIND_ASK:
            return 130
        text = str(row.payload.get("text") or "")
        if not text.strip():
            return 44
        fm = self._metrics()
        per_line = max(1, self._measure_width() // max(1, fm.averageCharWidth()))
        lines = 0
        for para in text.split("\n"):
            lines += max(1, -(-len(para) // per_line))
        return int(lines * fm.lineSpacing() + 30)

    def _rebuild_offsets(self) -> None:
        """Präfix-Summe neu aufbauen.

        Gemessen kostete der Python-Aufsummier-Loop 6 ms für 14 301 Zeilen —
        bei fast zwei Aufrufen pro Scroll-Schritt ein Drittel der Laufzeit.
        ``accumulate`` summed in C auf; geblieben ist nur das Durchlaufen.
        """
        heights = []
        append = heights.append
        for row in self._rows:
            height = row.height
            if height <= 0:
                height = self._row_height(row)
            append(height + ROW_SPACING)
        self._offsets = [0, *accumulate(heights)]
        self._offsets_dirty = False

    def _y_of(self, idx: int) -> int:
        if idx <= 0:
            return 0
        if idx >= len(self._offsets):
            return self._offsets[-1]
        return self._offsets[idx]

    def _total_height(self) -> int:
        return self._offsets[-1] if self._offsets else 0

    def _floor_index(self, y: int) -> int:
        """Letzte Zeile, deren Oberkante bei ``y`` oder darüber liegt — O(log n)."""
        last = len(self._rows) - 1
        lo, hi, found = 0, last, 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if self._offsets[mid] <= y:
                found = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return found

    def _visible_range(self) -> tuple[int, int]:
        """Erste und letzte Zeile im Viewport.

        Die Oberkante ist die Zeile, die ``top`` **schneidet** (nicht die erste
        mit ``y < bottom`` — die wäre die unterste Zeile und hätte den Feed auf
        ein Band am Rand schrumpfen lassen).
        """
        if not self._rows:
            return (0, -1)
        top = self.verticalScrollBar().value()
        bottom = top + self.viewport().height()
        first = self._floor_index(top)
        last = self._floor_index(max(top, bottom - 1))
        return (first, max(first, last))

    def _update_range(self) -> None:
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, self._total_height() - self.viewport().height()))
        bar.setPageStep(self.viewport().height())

    def _schedule_layout(self) -> None:
        """Sichtbarkeit sofort auffrischen — bewusst synchron, kein Null-Timer.

        Ein Null-Timer war die erste Idee und hat den Feed leer gefressen: der
        dauerlaufende Nachmess-Timer hat ihn verhungern lassen (gemessen:
        ~5 s lang kein einziges Widget, Viewport komplett leer). Ein
        Refresh kostet hier nur die Zeilen des Viewports plus Overscan.
        """
        if self._syncing:
            self._sync_pending = True
            return
        self._sync_pending = False
        self._sync_visible()

    # --------------------------------------------------------------- Widgets

    def widget_for(self, idx: int) -> QWidget | None:
        return self._widgets.get(idx)

    def scroll_to_end(self) -> None:
        """Ans Ende springen — als eigene Bewegung werten, nicht als Nutzer.

        Ein Springen nach unten (Senden, Chat öffnen, Folgen) darf den Feed
        nicht in den Platzhalter-Modus schicken: sonst stehen statt der
        Antwort-Blase Textstreifen im Bild.
        """
        bar = self.verticalScrollBar()
        self._own_scroll = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._own_scroll = False

    def _ensure_widget(self, idx: int, *, allow_placeholder: bool = True) -> QWidget | None:
        widget = self._widgets.get(idx)
        if widget is not None:
            return widget
        row = self._rows[idx]
        widget = self._take_recycled(row.key)
        placeholder = False
        if widget is None:
            if allow_placeholder and self._placeholder_mode() and idx not in self._pinned:
                widget = self._placeholder_factory(row, idx)
                placeholder = widget is not None
            if widget is None:
                widget = self._factory(row, idx)
                if widget is None:
                    return None
        if placeholder:
            widget.setProperty(_PLACEHOLDER_PROPERTY, True)
            widget.setParent(self.viewport())
            widget.show()
        else:
            widget.setParent(self.viewport())
            widget.installEventFilter(self)
            widget.show()
        # Auch aus dem Puff: die Zeilennummer hat sich geändert, und darüber
        # findet ein Layout-Event wieder zu seiner Zeile.
        widget.setProperty(_FEED_INDEX_PROPERTY, idx)
        self._widgets[idx] = widget
        return widget

    def adopt_widget_height(self, idx: int) -> None:
        """Zeile auf die Höhe ihres Widgets bringen (Auf-/Zuklappen).

        Ein virtueller Scroller setzt die Zeilenhöhe selbst. Klappt ein Block
        innen auf, wächst das Widget aber nicht von allein — gemessen blieb
        eine aufgeklappte Denk-Zeile bei 36 px, während ihr Text 146 px
        brauchte. Die Zeile muss der Inhaltshöhe folgen.
        """
        widget = self._widgets.get(idx)
        row = self.row_at(idx)
        if widget is None or row is None:
            return
        hint = widget.sizeHint().height()
        if hint <= 0 or hint == row.height:
            return
        row.height = hint
        row.measured = True
        self._epoch += 1
        self._cache.put(row.key, hint)
        # Bewusst nicht sofort neu aufsummieren: pro Scroll-Schritt feuern die
        # Layout-Events mehrerer Zeilen, und jede Präfix-Summe über 14 000
        # Zeilen kostete gemessen 6 ms. Der Sichtbarkeits-Lauf zieht einmal
        # am Ende zusammen.
        self._offsets_dirty = True
        self._schedule_layout()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize):
            # Die Zeile steht am Widget selbst — das Dictionary nach dem
            # Besitzer zu durchsuchen kostete bei 7 200 Events pro 100 Schritten
            # mehr, als die-height-Korrektur selbst.
            idx = watched.property(_FEED_INDEX_PROPERTY)
            if isinstance(idx, int):
                self.adopt_widget_height(idx)
        return super().eventFilter(watched, event)

    def _release(self, idx: int) -> None:
        """Zeile aus dem Bild nehmen — Widget bleibt, wenn es gebraucht werden kann."""
        widget = self._widgets.pop(idx, None)
        if widget is None:
            return
        row = self.row_at(idx)
        if row is None or row.kind == KIND_ASK or idx in self._pinned:
            # Frage-Karten tragen Antwortzustand, Live-Zeilen gehören dem Stream.
            widget.setParent(None)
            widget.deleteLater()
            return
        if self._is_placeholder(widget):
            # Ein Platzhalter ist kein Inhalt — würde in den Puff, stünde er
            # später als echte Zeile im Feed.
            widget.setParent(None)
            widget.deleteLater()
            return
        widget.hide()
        self._recycled.pop(row.key, None)
        self._recycled[row.key] = widget
        # Aelteste zuerst raus — das Dict hält die Einfüge-Reihenfolge, und
        # Wiederverwendung hängt den Schlüssel neu ans Ende.
        while len(self._recycled) > _RECYCLE_LIMIT:
            oldest = self._recycled.pop(next(iter(self._recycled)))
            oldest.setParent(None)
            oldest.deleteLater()

    def _take_recycled(self, key: str) -> QWidget | None:
        widget = self._recycled.pop(key, None)
        if widget is None:
            return None
        widget.show()
        return widget

    def _sync_visible(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self._sync_visible_inner()
        finally:
            self._syncing = False
            if self._sync_pending:
                self._sync_pending = False
                self._sync_visible()

    def _sync_visible_inner(self) -> None:
        if not self._rows:
            return
        if self._offsets_dirty:
            self._rebuild_offsets()
            self._update_range()
        self._reap_and_build()
        # Geschätzte Höhen im Sichtbaren sofort korrigieren. Die Hintergrund-
        # Nachmessung läuft von vorn nach hinten — wer ans Ende springt, landete
        # sonst genau so lange auf Schätzungen, bis der Lauf dort ankam.
        if self._measure_unmeasured():
            self._rebuild_offsets()
            self._update_range()
            self._force_reap_and_build()
        self.viewport().update()

    def _current_band(self) -> tuple[int, int]:
        """Zeilenband inklusive Overscan — der Maßstab für „hat sich was getan"."""
        first, last = self._visible_range()
        return (max(0, first - OVERSCAN), min(len(self._rows) - 1, last + OVERSCAN))

    def _force_reap_and_build(self) -> None:
        """Auch bei unverändertem Band neu aufbauen (Höhen haben sich geändert)."""
        self._band_epoch = -1
        self._band_offset = -1
        self._reap_and_build(force=True)

    def _reap_and_build(self, *, force: bool = False) -> None:
        """Zeilen außerhalb des Viewports verwerfen, sichtbare bauen und setzen.

        Zwei Aufgaben mit unterschiedlichem Auslöser:
        **Bauen/Verwerfen** nur, wenn das Band oder eine Höhe sich geändert
        hat — ein Scroll-Schritt feuert mehrere Layout-Events, und jeder lief
        bisher komplett durch (gemessen 26 ms pro Schritt). **Umpositionieren**
        muss immer, wenn der Offset sich geändert hat: die Widget-Y sind
        ``Zeilenposition − Scrollbalken``. Wer beides am Band festmacht, friert
        den Feed ein — bei hohen Zeilen bleibt das Band über mehrere Kerben
        gleich, und dann rührte sich nichts mehr, obwohl gescrollt wurde.
        """
        band = self._current_band()
        offset = self.verticalScrollBar().value()
        rebuilt = force or band != self._band or self._band_epoch != self._epoch
        if not rebuilt and offset == self._band_offset:
            return
        if not rebuilt:
            self._place_rows(offset)
            return
        self._band = band
        self._band_epoch = self._epoch
        first, last = band
        keep_from = max(0, first - OVERSCAN)
        keep_to = min(len(self._rows) - 1, last + OVERSCAN)
        for idx in list(self._widgets):
            if idx in self._pinned:
                continue
            if not keep_from <= idx <= keep_to:
                self._release(idx)
        for idx in sorted(self._pinned):
            if self._widgets.get(idx) is None:
                self._ensure_widget(idx)
        for idx in range(keep_from, keep_to + 1):
            self._ensure_widget(idx)
        self._place_rows(offset)

    def _place_rows(self, offset: int) -> None:
        """Alle gebauten Zeilen auf ihre Bildschirmposition setzen."""
        width = self.viewport().width()
        for idx, widget in self._widgets.items():
            widget.setGeometry(
                QRect(0, self._y_of(idx) - offset, width, self._row_height(self._rows[idx]))
            )
        self._band_offset = offset

    def _measure_unmeasured(self) -> bool:
        """Nur das Sichtbare (plus Overscan) nachmessen — ein bis zwei Dutzend."""
        first, last = self._visible_range()
        keep_from = max(0, first - OVERSCAN)
        keep_to = min(len(self._rows) - 1, last + OVERSCAN)
        width = self._measure_width()
        changed = False
        for idx in range(keep_from, keep_to + 1):
            row = self._rows[idx]
            if row.measured:
                continue
            measured = self._measure_row(idx, width)
            if measured <= 0:
                continue
            row.measured = True
            if measured != row.height:
                row.height = measured
                self._cache.put(row.key, measured)
                changed = True
        return changed

    # ----------------------------------------------------------- Nachmessung

    def _start_measuring(self) -> None:
        self._measure_from = 0
        if not self._measuring:
            self._measuring = True
            self._measure_timer.start()

    def _on_scroll_value(self, _value: int) -> None:
        if not self._own_scroll:
            self._note_scroll()

    def _note_scroll(self) -> None:
        """Nachmessung während der Nutzerbewegung anhalten.

        Gemessen (5145-Zeilen-Session, kalter Cache): pro Wheel-Schritt
        **113 ms**, wenn der Nachmess-Tick lief, und **2,4 ms**, wenn er
        fertig war. Der Tick mass 120 Zeilen Markdown synchron im GUI-Thread —
        das Scrollen wartete auf jeden Tick. Nach ``MEASURE_SCROLL_REST_MS``
        Ruhe geht es von selbst weiter.
        """
        if not self._measuring:
            return
        self._measure_timer.stop()
        # Solange weiter gescrollt wird, wird nicht scharfgestellt — sonst
        # bauen die Upgrade-Ticks mitten in der Bewegung teure Zeilen.
        self._upgrade_timer.stop()
        self._scroll_rest.start()

    def _after_scroll(self) -> None:
        """Ende der Scrollbewegung: nachmessen und wieder scharf stellen."""
        if self._measuring:
            self._measure_timer.start()
        self._upgrade_timer.start()

    def _is_placeholder(self, widget: QWidget | None) -> bool:
        return bool(widget is not None and widget.property(_PLACEHOLDER_PROPERTY))

    def _placeholder_mode(self) -> bool:
        return (
            self._placeholder_factory is not None
            and self._scroll_rest.isActive()
        )

    def _upgrade_tick(self) -> None:
        """Platzhalter durch echte Widgets ersetzen — Viewport zuerst.

        Stückweise, damit das Scharfstellen nicht als Ruckler kommt: alle
        auf einmal wären ~15 Zeilen × 4 ms in einem Tick.
        """
        if self._placeholder_factory is None or not self._widgets:
            self._upgrade_timer.stop()
            return
        first, last = self._visible_range()
        order = sorted(
            self._widgets,
            key=lambda i: (0 if first <= i <= last else 1, abs(i - first)),
        )
        swapped = 0
        for idx in order:
            if not self._is_placeholder(self._widgets.get(idx)):
                continue
            self._swap_placeholder(idx)
            swapped += 1
            if swapped >= UPGRADE_PER_TICK:
                break
        if not swapped:
            self._upgrade_timer.stop()

    def _swap_placeholder(self, idx: int) -> None:
        widget = self._widgets.pop(idx, None)
        if widget is None:
            return
        widget.setParent(None)
        widget.deleteLater()
        self._ensure_widget(idx, allow_placeholder=False)
        self._place_rows(self.verticalScrollBar().value())

    def _measure_chunk(self) -> None:
        """Höhen im Hintergrund nachmessen — die Ankerzeile bleibt stehen.

        Ein Tick nimmt sich Zeit, nicht Zeilen: das Zeitbudget hält jeden
        Einzelblock kurz genug, dass Scrollen dazwischen nicht ausrastet.
        """
        if self._measure_from >= len(self._rows):
            self._measuring = False
            self._measure_timer.stop()
            self._cache.flush()
            return
        anchor_row, anchor_offset = self._anchor()
        changed = False
        deadline = time.perf_counter() + MEASURE_BUDGET_MS / 1000.0
        width = self._measure_width()
        idx = self._measure_from
        while idx < len(self._rows):
            row = self._rows[idx]
            if not row.measured:
                # Schon gemessen (Sichtbares oder Cache) — überspringen, aber
                # die Brocken-Grenze trotzdem mitzählen.
                measured = self._measure_row(idx, width)
                if measured > 0:
                    row.measured = True
                    if measured != row.height:
                        row.height = measured
                        self._cache.put(row.key, measured)
                        changed = True
            idx += 1
            if idx - self._measure_from >= MEASURE_CHUNK:
                break
            if time.perf_counter() >= deadline:
                break
        self._measure_from = idx
        # Zwischendurch sichern: wer das Fenster mittendrin zumacht, soll beim
        # nächsten Öffnen nicht wieder bei null Schätzungen anfangen.
        if self._measure_from % 1200 < MEASURE_CHUNK:
            self._cache.flush()
        if changed:
            bar = self.verticalScrollBar()
            # Wer unten klebt, klebt weiter: die Gesamthöhe wächst beim
            # Korrigieren, und ein Anker auf eine Zeile mitten im Transcript
            # würde den Blick nach oben reißen.
            was_bottom = bar.value() >= bar.maximum() - 8
            self._epoch += 1
            self._rebuild_offsets()
            self._update_range()
            self._own_scroll = True
            try:
                if was_bottom:
                    bar.setValue(bar.maximum())
                else:
                    self._restore_anchor(anchor_row, anchor_offset)
            finally:
                self._own_scroll = False
            self._schedule_layout()

    def _measure_row(self, idx: int, width: int) -> int:
        row = self._rows[idx]
        widget = self._widgets.get(idx)
        if widget is not None and not self._is_placeholder(widget):
            # Ein gebautes Widget ist die Wahrheit — erst messen, dann schätzen.
            # Ohne Zuschlag: jede Überhöhung wird zu Luft unter der Blase, weil
            # der Feed der Zeile eine feste Höhe setzt.
            hint = widget.sizeHint().height()
            if hint > 0:
                return hint
        if row.kind != KIND_BUBBLE:
            return 0
        text = str(row.payload.get("text") or "")
        if not text.strip():
            return 44
        self._measure_doc.setTextWidth(width)
        self._measure_doc.setMarkdown(text)
        return int(self._measure_doc.size().height()) + 30

    def _anchor(self) -> tuple[int, int]:
        first, _ = self._visible_range()
        return (first, self.verticalScrollBar().value() - self._y_of(first))

    def _restore_anchor(self, row_idx: int, offset: int) -> None:
        self.verticalScrollBar().setValue(max(0, self._y_of(row_idx) + offset))

    # -------------------------------------------------------------- overrides

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fm = None
        self._epoch += 1
        if event.oldSize().width() != event.size().width():
            # Andere Spaltenbreite → jede gemessene Höhe ist eine andere, und
            # der Nachmesslauf beginnt von vorn.
            for row in self._rows:
                row.measured = False
                row.height = 0
            self._measure_from = 0
            self._start_measuring()
        self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()

    def set_scroll_step(self, pixels: int) -> None:
        """Pixel pro Mausrad-Kerbe — die vom Nutzer eingestellte Geschwindigkeit."""
        self._scroll_step = max(10, int(pixels))

    def scroll_step(self) -> int:
        return self._scroll_step

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = int(event.angleDelta().y())
        if delta == 0:
            event.ignore()
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            # Owner (2027-01-01): „SHIFT + MAUSRAD … messageweise, nicht
            # chatzeile weise". Eine Kerbe springt damit eine Nachricht weit —
            # Denk-Block, Tool-Spuren und Antwort gehören zusammen.
            self.scroll_by_message(1 if delta < 0 else -1)
            event.accept()
            self._note_scroll()
            self._schedule_layout()
            return
        # Ein Radkey nach unten ist negativ — das Vorzeichen dreht hier.
        dy = int(-delta / WHEEL_NOTCH * self._scroll_step)
        if dy:
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + dy)
        event.accept()
        self._schedule_layout()

    def message_anchors(self) -> list[int]:
        """Startzeile je Nachricht — für Shift+Rad.

        Eine Nachricht ist eine Nutzer-Blase oder der Block, der auf ihre
        Blase folgt (Denken, Tool-Spuren, Antwort). Sonst würde eine Kerbe
        midend eines Tool-Laufs halten und der Nutzer scant dieselbe Nachricht
        mehrfach.
        """
        anchors: list[int] = []
        pending: int | None = None
        for idx, row in enumerate(self._rows):
            if row.kind != KIND_BUBBLE:
                if pending is None:
                    pending = idx
                continue
            if str(row.payload.get("role") or "") == "You":
                anchors.append(idx)
                pending = None
            else:
                anchors.append(idx if pending is None else pending)
                pending = None
        return anchors

    def scroll_by_message(self, direction: int) -> int | None:
        """Eine Nachricht weit — ``direction`` 1 runter, -1 hoch."""
        anchors = self.message_anchors()
        if not anchors:
            return None
        top = self.verticalScrollBar().value()
        target: int | None = None
        if direction >= 0:
            for idx in anchors:
                if self._y_of(idx) > top + 1:
                    target = idx
                    break
            if target is None:
                return None
        else:
            for idx in anchors:
                if self._y_of(idx) < top - 1:
                    target = idx
            if target is None:
                target = anchors[0]
        self.verticalScrollBar().setValue(int(self._y_of(target)))
        return target

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        super().scrollContentsBy(dx, dy)
        self._schedule_layout()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._epoch += 1
        self._rebuild_offsets()
        self._update_range()
        self._schedule_layout()


