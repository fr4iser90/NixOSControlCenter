"""History-Sidebar: eigene Chats und importierte Sessions sind getrennt.

Owner (2027-01-01): „das sollte getrennt sein, das sollte dann eigene Reiter
haben … damit das nicht vertauscht wird". Gemessen wird der echte
``SessionSidebar``-Pfad: Standard-Ansicht zeigt nur eigene Sessions, der
Quell-Reiter wechselt die Liste, und ein importierter Eintrag nennt seine
Quelle statt „— · —".
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOT = ROOT / "nixos/modules/specialized/ncc-assistant"
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication

    _HAS_QT = True
except Exception:  # noqa: BLE001 — Gate-Umgebungen ohne PySide6 skippen still
    _HAS_QT = False

if _HAS_QT:
    from PySide6.QtCore import Qt  # noqa: E402
    from PySide6.QtWidgets import QLabel  # noqa: E402

    from core.runtime.history import (  # noqa: E402
        SOURCE_NCC,
        SOURCE_QWEN,
        save_session,
    )
    from harness.transcript import qwen as _qwen_mod  # noqa: E402
    from window.app import SessionSidebar, SessionRow  # noqa: E402


def _seed() -> None:
    save_session(
        {
            "id": "own-1",
            "title": "eigener Chat",
            "messages": [{"role": "user", "content": "hallo"}],
        }
    )
    save_session(
        {
            "id": "own-2",
            "title": "zweiter eigener Chat",
            "messages": [{"role": "user", "content": "hallo"}],
        }
    )
    save_session(
        {
            "id": "imp-1",
            "title": "importierte Qwen-Session",
            "messages": [{"role": "user", "content": "hallo"}],
            "source": SOURCE_QWEN,
            "qwen_session_id": "qwen-abc",
        }
    )


def _ids(sidebar) -> list[str]:
    out = []
    for i in range(sidebar.list.count()):
        item = sidebar.list.item(i)
        if item is not None:
            out.append(str(item.data(Qt.ItemDataRole.UserRole)))
    return out


@unittest.skipUnless(_HAS_QT, "PySide6 nicht verfügbar")
class SessionSourceTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="ncc-tabs-")
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self._tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        # Der Qwen-Reiter lists lebende Sessions. Ohne diese Sperre läse der
        # Test die echten ~/.qwen des Rechners — grün heute, morgen anders.
        self._qwen_home = Path(self._tmp.name) / "qwen-projects"
        self._qwen_home.mkdir()
        q_patcher = mock.patch.object(_qwen_mod, "QWEN_CHATS", self._qwen_home)
        q_patcher.start()
        self.addCleanup(q_patcher.stop)
        _seed()

    def test_default_view_lists_only_own_sessions(self):
        sb = SessionSidebar()
        sb.refresh()
        self.assertEqual(sb.source, SOURCE_NCC)
        self.assertEqual(sorted(_ids(sb)), ["own-1", "own-2"])
        self.assertIn("ncc-assistant", sb._hint.text())

    def test_source_tab_switches_the_list_and_the_hint(self):
        sb = SessionSidebar()
        sb.refresh()
        sb._source_btns[SOURCE_QWEN].click()
        self.assertEqual(sb.source, SOURCE_QWEN)
        self.assertEqual(_ids(sb), ["imp-1"])
        self.assertIn("Qwen", sb._hint.text())
        self.assertTrue(sb._source_btns[SOURCE_QWEN].isChecked())
        self.assertFalse(sb._source_btns[SOURCE_NCC].isChecked())

    def test_imported_row_names_its_source_instead_of_a_dash(self):
        sb = SessionSidebar()
        sb.show_source(SOURCE_QWEN)
        item = sb.list.item(0)
        assert item is not None
        row = sb.list.itemWidget(item)
        assert isinstance(row, SessionRow)
        labels = [w.text() for w in row.findChildren(QLabel)]
        self.assertTrue(any("Qwen Code" in t for t in labels), labels)

    def test_a_live_session_outranks_its_stale_copy(self):
        """Owner (2027-01-02): „live lesen".

        Die Kopie im Assistant-Store ist eine Momentaufnahme. Steht im Reiter
        auch die lebende Session dazu, zählt die — sonst stünden zwei
        Versionen derselben Session nebeneinander und niemand wüsste, welche
        stimmt.
        """
        import json

        chats = self._qwen_home / "-tmp-probe" / "chats"
        chats.mkdir(parents=True)
        (chats / "qwen-abc.jsonl").write_text(
            json.dumps({"type": "user", "cwd": "/tmp/projekt",
                        "message": {"parts": [{"text": "hallo"}]}}) + "\n",
            encoding="utf-8",
        )
        sb = SessionSidebar()
        sb.show_source(SOURCE_QWEN)
        entries = sb._entries()
        self.assertEqual([e["id"] for e in entries], ["qwen-abc"])
        self.assertTrue(entries[0]["live"])

        row = sb.list.itemWidget(sb.list.item(0))
        assert isinstance(row, SessionRow)
        labels = [w.text() for w in row.findChildren(QLabel)]
        self.assertTrue(any("live" in t for t in labels), labels)

    def test_a_copy_without_its_source_stays_listed(self):
        """Ist die Qwen-Datei weg, darf die Kopie nicht verschwinden."""
        sb = SessionSidebar()
        sb.show_source(SOURCE_QWEN)
        entries = sb._entries()
        self.assertEqual([e["id"] for e in entries], ["imp-1"])
        self.assertFalse(entries[0].get("live"))

    def test_show_source_jumps_to_the_owning_tab(self):
        sb = SessionSidebar()
        sb._source_btns[SOURCE_QWEN].click()
        sb.show_source(SOURCE_NCC, "own-1")
        self.assertEqual(sb.source, SOURCE_NCC)
        self.assertEqual(sorted(_ids(sb)), ["own-1", "own-2"])
        current = sb.list.currentItem()
        assert current is not None
        self.assertEqual(current.data(Qt.ItemDataRole.UserRole), "own-1")


if __name__ == "__main__":
    unittest.main(verbosity=2)