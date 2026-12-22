"""Unit tests for voice-control duration parsing (no Nix, no audio, no network)."""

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

from voice.config import MAX_TIMER_SECONDS  # noqa: E402
from voice.duration import humanize_seconds, parse_duration  # noqa: E402


class ParseDurationTests(unittest.TestCase):
    def test_digit_forms(self):
        self.assertEqual(parse_duration("1 stunde"), 3600)
        self.assertEqual(parse_duration("90 minuten"), 5400)
        self.assertEqual(parse_duration("30 min"), 1800)
        self.assertEqual(parse_duration("10 sekunden"), 10)
        self.assertEqual(parse_duration("2 tag"), 172800)

    def test_word_forms(self):
        self.assertEqual(parse_duration("eine stunde"), 3600)
        self.assertEqual(parse_duration("zwei stunde"), 7200)
        self.assertEqual(parse_duration("eine minute"), 60)

    def test_half_forms(self):
        self.assertEqual(parse_duration("halbe stunde"), 1800)
        self.assertEqual(parse_duration("half an hour"), 1800)

    def test_decimal_comma(self):
        self.assertEqual(parse_duration("1,5 stunden"), 5400)
        self.assertEqual(parse_duration("1.5 stunden"), 5400)

    def test_english(self):
        self.assertEqual(parse_duration("5 minutes"), 300)
        self.assertEqual(parse_duration("1 hour 30 minutes"), 5400)

    def test_sum_of_units(self):
        self.assertEqual(parse_duration("1 stunde 30 minuten"), 5400)

    def test_negative_is_rejected(self):
        self.assertIsNone(parse_duration("-5 minuten"))
        self.assertIsNone(parse_duration("stell einen timer für -10 min"))

    def test_unparseable(self):
        self.assertIsNone(parse_duration("quatsch"))
        self.assertIsNone(parse_duration(""))
        self.assertIsNone(parse_duration("timer"))

    def test_cap(self):
        self.assertEqual(parse_duration("100 tag"), MAX_TIMER_SECONDS)
        self.assertLessEqual(parse_duration("100 tag"), MAX_TIMER_SECONDS)

    def test_zero_rejected(self):
        self.assertIsNone(parse_duration("0 stunde"))


class HumanizeTests(unittest.TestCase):
    def test_german_labels(self):
        self.assertEqual(humanize_seconds(3600), "1 Stunde")
        self.assertEqual(humanize_seconds(7200), "2 Stunden")
        self.assertEqual(humanize_seconds(5400), "90 Minuten")
        self.assertEqual(humanize_seconds(90), "90 Sekunden")
        self.assertEqual(humanize_seconds(86400), "1 Tag")
        self.assertEqual(humanize_seconds(172800), "2 Tage")


if __name__ == "__main__":
    unittest.main()