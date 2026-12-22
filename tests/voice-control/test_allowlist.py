"""Unit tests for the voice-control allowlist — the security core.

Voice text must never reach argv; {{seconds}} is the only interpolation and
takes a parsed integer or nothing.
"""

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

from voice.allowlist import interpolate, match_allowlist  # noqa: E402
from voice.config import Action  # noqa: E402
from voice.duration import fold  # noqa: E402

GAMES = [
    Action(name="wow", phrases=["wow", "world of warcraft"],
           argv=["steam", "steam://run/1284210"]),
    Action(name="timer-slot", phrases=["timer"],
           argv=["run", "--on-active={{seconds}}", "notify"]),
]


class MatchTests(unittest.TestCase):
    def test_phrase_substring_match(self):
        plan = match_allowlist(fold("starte wow forever"), GAMES)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.label, "wow")
        self.assertEqual(plan.argv, ["steam", "steam://run/1284210"])

    def test_case_and_umlaut_insensitive(self):
        plan = match_allowlist(fold("Starte WORLD OF WARCLASSIC"), GAMES)
        # "world of warcraft" is not present — must NOT match the wow entry.
        self.assertIsNone(plan)
        plan2 = match_allowlist(fold("starte world of warcraft"), GAMES)
        self.assertIsNotNone(plan2)

    def test_no_match(self):
        self.assertIsNone(match_allowlist(fold("öffne rechner"), GAMES))

    def test_voice_text_never_enters_argv(self):
        # A malicious transcript matching a phrase must not alter the argv.
        text = fold("starte wow; rm -rf /_home")
        plan = match_allowlist(text, GAMES)
        self.assertEqual(plan.argv, ["steam", "steam://run/1284210"])

    def test_regex_phrase(self):
        actions = [Action(name="x", phrases=[r"wow.*classic"], argv=["true"])]
        self.assertIsNotNone(match_allowlist(fold("starte wow classic heute"), actions))
        self.assertIsNone(match_allowlist(fold("starte wow"), actions))

    def test_invalid_regex_phrase_is_skipped(self):
        actions = [Action(name="x", phrases=["[unclosed"], argv=["true"])]
        self.assertIsNone(match_allowlist(fold("whatever"), actions))


class InterpolateTests(unittest.TestCase):
    def test_seconds_substituted(self):
        argv = ["run", "--on-active={{seconds}}"]
        self.assertEqual(interpolate(argv, 3600), ["run", "--on-active=3600"])

    def test_missing_seconds_blocks(self):
        argv = ["run", "--on-active={{seconds}}"]
        self.assertIsNone(interpolate(argv, None))

    def test_non_int_seconds_blocked(self):
        argv = ["run", "--on-active={{seconds}}"]
        for bad in ("3600", "3600; rm", 36.5, -5, 0):
            self.assertIsNone(interpolate(argv, bad), f"accepted {bad!r}")

    def test_placeholder_action_requires_seconds(self):
        # timer-slot action without a parsed duration must not match.
        self.assertIsNone(match_allowlist(fold("timer"), GAMES, seconds=None))
        plan = match_allowlist(fold("timer"), GAMES, seconds=1800)
        self.assertEqual(plan.argv, ["run", "--on-active=1800", "notify"])


class ActionValidationTests(unittest.TestCase):
    def test_from_dict_ok(self):
        action = Action.from_dict(
            {"name": "a", "phrases": ["p"], "argv": ["run"], "description": "d"}
        )
        self.assertEqual(action.name, "a")

    def test_from_dict_rejects_incomplete(self):
        for bad in (
            {"name": "", "phrases": ["p"], "argv": ["run"]},
            {"name": "a", "phrases": [], "argv": ["run"]},
            {"name": "a", "phrases": ["p"], "argv": []},
            {},
        ):
            with self.assertRaises(ValueError):
                Action.from_dict(bad)


if __name__ == "__main__":
    unittest.main()