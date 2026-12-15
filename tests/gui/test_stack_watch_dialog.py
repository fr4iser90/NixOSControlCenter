#!/usr/bin/env python3
"""Smoke: the Stacks GUI watch-settings dialog round-trips the user watch config.

Builds the dialog from an /etc-like defaults file, applies a user-layer
override, saves, and reads the user layer back. Both watch config paths are
pointed at a tmp dir — the real ~/.config is never touched.

  python3 tests/gui/test_stack_watch_dialog.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NIXOS = REPO / "nixos"
PAGE = NIXOS / "modules/infrastructure/stack-manager/ui/gui/page.py"
GUI_PY = NIXOS / "core/management/gui-engine/python"
ASSISTANT_PY = NIXOS / "modules/specialized/ncc-assistant"

_HAS_QT = importlib.util.find_spec("PySide6") is not None


def _load_page_module():
    for path in (PAGE.parent, GUI_PY, ASSISTANT_PY):
        ps = str(path)
        if ps not in sys.path:
            sys.path.insert(0, ps)
    os.environ.setdefault("NCC_HOST_POLICY", '{"dangerousIgnore":false,"autoBuild":false}')
    os.environ.setdefault("NCC_GUI_CATALOG", "[]")
    os.environ["NIXOS_DIR"] = str(NIXOS)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    spec = importlib.util.spec_from_file_location("ncc_page_stack_watch_dialog", PAGE)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {PAGE}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(_HAS_QT, "no PySide6 — Qt dialog test skipped")
class WatchDialogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.page = _load_page_module()
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.etc_cfg = root / "etc.json"
        self.user_cfg = root / "stack-health-watch.json"
        self._orig_etc, self._orig_user = self.page._WATCH_ETC, self.page._WATCH_USER
        self.page._WATCH_ETC = self.etc_cfg
        self.page._WATCH_USER = self.user_cfg
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])

    def tearDown(self) -> None:
        self.page._WATCH_ETC = self._orig_etc
        self.page._WATCH_USER = self._orig_user
        self._tmp.cleanup()

    def _hosts(self, dlg) -> list[str]:
        return [dlg.hosts.item(i).text() for i in range(dlg.hosts.count())]

    def test_dialog_reflects_etc_then_user_layer(self):
        self.etc_cfg.write_text(
            json.dumps(
                {"enable": True, "interval": "5m", "show": "all", "hosts": ["docker@core"]}
            ),
            encoding="utf-8",
        )
        dlg = self.page.WatchSettingsDialog()
        self.assertTrue(dlg.enable.isChecked())
        self.assertTrue(dlg.notify_cb.isChecked())
        self.assertTrue(dlg.tray_cb.isChecked())
        self.assertEqual(dlg.interval.text(), "5m")
        self.assertEqual(dlg.show_cb.currentData(), "all")
        self.assertEqual(self._hosts(dlg), ["docker@core"])

        # The user layer overrides per key; missing keys fall back to /etc.
        self.user_cfg.write_text(
            json.dumps({"show": "running", "hosts": []}), encoding="utf-8"
        )
        dlg2 = self.page.WatchSettingsDialog()
        self.assertEqual(dlg2.show_cb.currentData(), "running")
        self.assertEqual(self._hosts(dlg2), [])
        self.assertEqual(dlg2.interval.text(), "5m")  # /etc fallback intact

    def test_save_writes_user_layer_with_all_keys(self):
        self.etc_cfg.write_text(json.dumps({"interval": "5m"}), encoding="utf-8")
        dlg = self.page.WatchSettingsDialog()
        dlg.notify_cb.setChecked(False)
        dlg.interval.setText("10m")
        dlg.show_cb.setCurrentIndex(dlg.show_cb.findData("problems"))
        dlg.host_input.setText("docker@other")
        dlg._add_host()
        dlg._save()
        saved = json.loads(self.user_cfg.read_text(encoding="utf-8"))
        self.assertEqual(
            saved,
            {
                "enable": True,
                "notify": False,
                "tray": True,
                "interval": "10m",
                "show": "problems",
                "hosts": ["docker@other"],
            },
        )

    def test_invalid_interval_blocks_save(self):
        self.etc_cfg.write_text("{}", encoding="utf-8")
        dlg = self.page.WatchSettingsDialog()
        dlg.interval.setText("soon")
        dlg._save()
        self.assertFalse(self.user_cfg.exists(), "invalid interval must not write")
        self.assertFalse(dlg.error.isHidden())


if __name__ == "__main__":
    unittest.main(verbosity=2)