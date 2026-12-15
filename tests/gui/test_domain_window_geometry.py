#!/usr/bin/env python3
"""Smoke: standalone domain windows persist their geometry via window_geom.

Exercises the full chain (domain_gui._DomainWindow -> ncc_gui.window_geom ->
Qt restoreGeometry) against an in-memory QSettings fake — no real config is
written. Covers: default size on first open, per-domain keys staying separate,
and a resize surviving close + relaunch.

  python3 tests/gui/test_domain_window_geometry.py
"""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NIXOS = REPO / "nixos"
GUI_PY = NIXOS / "core/management/gui-engine/python"
ASSISTANT_PY = NIXOS / "modules/specialized/ncc-assistant"

_HAS_QT = importlib.util.find_spec("PySide6") is not None


def _load_modules():
    for path in (GUI_PY, ASSISTANT_PY):
        ps = str(path)
        if ps not in sys.path:
            sys.path.insert(0, ps)
    os.environ.setdefault("NCC_HOST_POLICY", '{"dangerousIgnore":false,"autoBuild":false}')
    os.environ.setdefault("NCC_GUI_CATALOG", "[]")
    os.environ["NIXOS_DIR"] = str(NIXOS)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import ncc_gui.window_geom as window_geom

    spec = importlib.util.spec_from_file_location(
        "ncc_domain_gui_under_test",
        GUI_PY / "ncc_gui" / "domain_gui.py",
    )
    if spec is None or spec.loader is None:
        raise ImportError("cannot load domain_gui.py")
    domain_gui = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = domain_gui
    spec.loader.exec_module(domain_gui)
    return domain_gui, window_geom


@unittest.skipUnless(_HAS_QT, "no PySide6 — Qt geometry test skipped")
class DomainWindowGeometryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.domain_gui, self.window_geom = _load_modules()
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])
        store: dict = {}
        self.store = store

        class FakeQSettings:
            def value(self, key):
                return store.get(key)

            def setValue(self, key, value):
                store[key] = value

        self._orig_qs = self.window_geom._qs
        self.window_geom._qs = lambda: FakeQSettings()

    def tearDown(self) -> None:
        self.window_geom._qs = self._orig_qs

    def _open(self, domain_id):
        win = self.domain_gui._DomainWindow(domain_id)
        win.show()
        self.app.processEvents()
        return win

    def test_first_open_uses_default_size(self):
        from PySide6.QtCore import QSize

        win = self._open("stacks")
        self.assertEqual(win.size(), QSize(960, 640))
        self.assertNotIn("geometry/domain/stacks", self.store)
        win.close()

    def test_resize_survives_close_and_relaunch(self):
        # Sizes stay below the 800×800 offscreen virtual screen — Qt clamps
        # restored geometry to the screen, so bigger targets would test the
        # platform clamp instead of the persistence chain.
        win = self._open("stacks")
        win.resize(750, 600)
        self.app.processEvents()
        win.close()  # closeEvent persists
        self.assertIn("geometry/domain/stacks", self.store)

        win2 = self._open("stacks")
        self.assertEqual(win2.size().width(), 750)
        self.assertEqual(win2.size().height(), 600)
        win2.close()

    def test_domain_keys_stay_separate(self):
        win = self._open("stacks")
        win.resize(1100, 700)
        self.app.processEvents()
        win.close()

        other = self._open("network")  # different key → default, not 1100×700
        self.assertEqual(other.size().width(), 960)
        other.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)