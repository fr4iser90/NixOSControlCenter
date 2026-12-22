"""Unit tests for voice-control intent parsing (rule-based, DE+EN)."""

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

from voice.intents import parse, strip_wake_word  # noqa: E402


class WakeWordTests(unittest.TestCase):
    def test_strip_jarvis(self):
        self.assertEqual(strip_wake_word("Jarvis, stell einen Timer"), "stell einen timer")

    def test_strip_comma_variant(self):
        # Folding lowercases; the comma is stripped by the parser pipeline.
        self.assertTrue(strip_wake_word("hey jarvis starte wow").startswith("starte"))

    def test_no_wake_word(self):
        self.assertEqual(strip_wake_word("starte wow"), "starte wow")

    def test_only_wake_word(self):
        self.assertEqual(strip_wake_word("jarvis"), "")


class IntentTests(unittest.TestCase):
    def test_timer_german(self):
        intent = parse("Jarvis, stell ein Timer für 1 Stunde")
        self.assertEqual(intent.kind, "timer")
        self.assertEqual(intent.seconds, 3600)

    def test_timer_auf(self):
        intent = parse("timer auf 30 minuten")
        self.assertEqual(intent.kind, "timer")
        self.assertEqual(intent.seconds, 1800)

    def test_timer_english(self):
        intent = parse("set a timer for 10 minutes")
        self.assertEqual(intent.kind, "timer")
        self.assertEqual(intent.seconds, 600)

    def test_timer_without_duration_is_unknown(self):
        intent = parse("stell einen timer")
        self.assertEqual(intent.kind, "unknown")

    def test_timer_cancel_beats_timer(self):
        intent = parse("timer abbrechen")
        self.assertEqual(intent.kind, "timer_cancel")

    def test_timer_cancel_english(self):
        self.assertEqual(parse("cancel timer").kind, "timer_cancel")
        self.assertEqual(parse("stop the timer").kind, "timer_cancel")

    def test_launch_german(self):
        intent = parse("jarvis starte wow forever")
        self.assertEqual(intent.kind, "launch")
        self.assertEqual(intent.target, "wow forever")

    def test_launch_umlaut_folding(self):
        intent = parse("öffne Firefox")
        self.assertEqual(intent.kind, "launch")
        self.assertEqual(intent.target, "firefox")

    def test_launch_english(self):
        intent = parse("open discord")
        self.assertEqual(intent.kind, "launch")
        self.assertEqual(intent.target, "discord")

    def test_mute(self):
        self.assertEqual(parse("mach stumm").kind, "mute")
        self.assertEqual(parse("ton aus").kind, "mute")

    def test_unmute(self):
        self.assertEqual(parse("ton an").kind, "unmute")
        self.assertEqual(parse("unmute").kind, "unmute")

    def test_volume(self):
        self.assertEqual(parse("lauter").kind, "volume_up")
        self.assertEqual(parse("leiser").kind, "volume_down")
        self.assertEqual(parse("turn it up").kind, "volume_up")
        self.assertEqual(parse("turn it down").kind, "volume_down")

    def test_unknown(self):
        self.assertEqual(parse("was kann ich sagen").kind, "unknown")
        self.assertEqual(parse("").kind, "unknown")
        self.assertEqual(parse("jarvis").kind, "unknown")

    def test_raw_preserved(self):
        intent = parse("Jarvis, lauter")
        self.assertEqual(intent.raw, "Jarvis, lauter")


if __name__ == "__main__":
    unittest.main()