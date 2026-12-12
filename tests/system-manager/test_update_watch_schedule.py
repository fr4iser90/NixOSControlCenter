#!/usr/bin/env python3
"""Schedule + update command for the NCC update watch (no Qt, no network)."""

from __future__ import annotations

import importlib.util
import unittest
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO
    / "nixos"
    / "core"
    / "management"
    / "system-manager"
    / "components"
    / "update-watcher"
    / "watch.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("ncc_update_watch", SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class UpdateWatchScheduleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_period_waits_for_a_baseline(self) -> None:
        now = datetime(2026, 12, 12, 15, 0, 0)
        self.assertFalse(self.mod.due("off", None, now))
        self.assertFalse(self.mod.due("", None, now))
        self.assertFalse(self.mod.due("hourly", None, now))
        self.assertFalse(self.mod.due("daily", now, now))
        self.assertTrue(
            self.mod.due("hourly", datetime(2026, 12, 12, 13, 0, 0), now)
        )
        self.assertFalse(
            self.mod.due("weekly", datetime(2026, 12, 11, 15, 0, 0), now)
        )

    def test_clock_catches_up_after_sleep(self) -> None:
        now = datetime(2026, 12, 12, 15, 5, 0)
        self.assertTrue(self.mod.due("09:00", datetime(2026, 12, 11, 9, 0, 0), now))
        self.assertTrue(self.mod.due("09:00", None, now))

    def test_clock_waits_until_the_slot(self) -> None:
        now = datetime(2026, 12, 12, 8, 0, 0)
        self.assertFalse(self.mod.due("09:30", datetime(2026, 12, 11, 9, 30, 0), now))
        later = datetime(2026, 12, 12, 15, 0, 0)
        self.assertFalse(self.mod.due("09:00", datetime(2026, 12, 12, 9, 0, 0), later))

    def test_update_argv_is_system_update_only(self) -> None:
        argv = self.mod.update_argv(
            {"branch": "main", "autoBuild": False},
            {
                "github": {"status": "update-available", "branch": "main"},
                "nixos": {"status": "update-available"},
            },
        )
        self.assertIsNotNone(argv)
        assert argv is not None
        self.assertIn("--remote", argv)
        self.assertNotIn("--with-channels", argv)
        self.assertNotIn("--channels", argv)
        self.assertNotIn("--auto-build", argv)

    def test_diverged_does_not_start_update(self) -> None:
        argv = self.mod.update_argv(
            {"branch": "main"},
            {"github": {"status": "diverged", "branch": "main"}},
        )
        self.assertIsNone(argv)
        self.assertTrue(self.mod.actionable({"github": {"status": "diverged"}}))
        self.assertFalse(self.mod.actionable({"github": {"status": "differs"}}))

    def test_nixos_release_does_not_system_update(self) -> None:
        argv = self.mod.update_argv(
            {"branch": "main", "autoBuild": True},
            {
                "github": {"status": "current", "branch": "main"},
                "nixos": {"status": "update-available"},
            },
        )
        self.assertIsNone(argv)

    def test_rejects_bad_branch(self) -> None:
        argv = self.mod.update_argv(
            {"branch": "main"},
            {"github": {"status": "update-available", "branch": "main;rm"}},
        )
        self.assertIsNone(argv)


if __name__ == "__main__":
    unittest.main()
