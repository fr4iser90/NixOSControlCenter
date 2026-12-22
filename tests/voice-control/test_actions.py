"""Unit tests for built-in action argv construction and reply texts."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "nixos/modules/specialized/voice-control"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice import actions  # noqa: E402
from voice.allowlist import ActionPlan  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402
from voice.intents import Intent  # noqa: E402

CFG = VoiceConfig.from_env({})


class BuiltinPlanTests(unittest.TestCase):
    def test_timer_argv(self):
        plan = actions.builtin_plan(Intent(kind="timer", seconds=3600), CFG)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.source, "builtin")
        self.assertIn("--user", plan.argv)
        self.assertIn("--on-active=3600", plan.argv)
        self.assertIn("--unit=ncc-voice-timer", plan.argv)
        # Absolute tool paths from config, not bare names.
        self.assertEqual(plan.argv[0], CFG.bins["systemd_run"])

    def test_timer_without_seconds_is_none(self):
        self.assertIsNone(actions.builtin_plan(Intent(kind="timer"), CFG))
        self.assertIsNone(actions.builtin_plan(Intent(kind="timer", seconds=0), CFG))

    def test_timer_cancel_argv(self):
        plan = actions.builtin_plan(Intent(kind="timer_cancel"), CFG)
        self.assertEqual(plan.argv[:3], [CFG.bins["systemctl"], "--user", "stop"])
        self.assertIn("ncc-voice-timer.timer", plan.argv)

    def test_volume_argv(self):
        up = actions.builtin_plan(Intent(kind="volume_up"), CFG)
        self.assertEqual(up.argv, [CFG.bins["wpctl"], "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"])
        down = actions.builtin_plan(Intent(kind="volume_down"), CFG)
        self.assertEqual(down.argv[3], "5%-")

    def test_mute_toggles(self):
        for kind in ("mute", "unmute"):
            plan = actions.builtin_plan(Intent(kind=kind), CFG)
            self.assertEqual(plan.argv, [CFG.bins["wpctl"], "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])

    def test_launch_is_not_builtin(self):
        self.assertIsNone(actions.builtin_plan(Intent(kind="launch", target="wow"), CFG))
        self.assertIsNone(actions.builtin_plan(Intent(kind="unknown"), CFG))


class ReplyTextTests(unittest.TestCase):
    def setUp(self):
        self.timer_plan = ActionPlan(argv=["x"], label="timer", source="builtin")

    def test_timer_confirmation(self):
        text = actions.reply_text(
            Intent(kind="timer", seconds=3600), self.timer_plan, True, 0
        )
        self.assertEqual(text, "Timer für 1 Stunde gestellt.")

    def test_failure_prefix(self):
        text = actions.reply_text(
            Intent(kind="timer", seconds=60), self.timer_plan, True, 1
        )
        self.assertTrue(text.startswith("Aktion fehlgeschlagen: "))

    def test_unknown(self):
        self.assertEqual(actions.reply_text(Intent(kind="unknown"), None, False, None), "Befehl nicht verstanden.")

    def test_no_allowlist_match(self):
        text = actions.reply_text(Intent(kind="launch", target="x"), None, False, None)
        self.assertEqual(text, "Diese Aktion ist nicht freigegeben.")

    def test_dry_run_has_no_failure_prefix(self):
        text = actions.reply_text(
            Intent(kind="volume_up"), ActionPlan(argv=["x"], label="v", source="builtin"), False, None
        )
        self.assertEqual(text, "Lauter.")


if __name__ == "__main__":
    unittest.main()