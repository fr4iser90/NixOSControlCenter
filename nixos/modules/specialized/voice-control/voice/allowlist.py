"""Allowlist matching + argv safety. Stdlib only.

Security model (the whole point of this module):

- Actions are declarative Nix options: ``{ name, phrases, argv }``.
- Transcribed voice text is used ONLY for phrase matching — it is never
  interpolated into argv.
- The single exception is the ``{{seconds}}`` placeholder, which is replaced
  with ``str(int(seconds))`` — a parsed integer, nothing else. If an argv uses
  the placeholder but the intent carries no seconds, the action does not match.
- Execution always goes through ``subprocess.run(argv)`` without a shell, so
  there is no quoting/injection surface at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .config import Action
from .duration import fold

SECONDS_PLACEHOLDER = "{{seconds}}"


@dataclass(frozen=True)
class ActionPlan:
    argv: list[str]
    label: str
    source: str  # "builtin" | "allowlist"


def _phrase_matches(phrase: str, folded_text: str) -> bool:
    p = fold(phrase).strip()
    if not p:
        return False
    if re.search(r"[()\[\]{}|?*+\\^$.]", p):
        try:
            return re.search(p, folded_text) is not None
        except re.error:
            return False
    return p in folded_text


def interpolate(argv: list[str], seconds: int | None) -> list[str] | None:
    """Substitute {{seconds}} with the parsed integer — or None when unsafe.

    Returns None if a placeholder is present but ``seconds`` is not a positive
    int (a voice transcript can never smuggle text into the command line).
    """
    out: list[str] = []
    for element in argv:
        if SECONDS_PLACEHOLDER in element:
            # bool is an int subclass — str(True) == "True" must never land in argv.
            if (
                seconds is None
                or isinstance(seconds, bool)
                or not isinstance(seconds, int)
                or seconds <= 0
            ):
                return None
            element = element.replace(SECONDS_PLACEHOLDER, str(int(seconds)))
        out.append(element)
    if not out or not all(isinstance(e, str) and e for e in out):
        return None
    return out


def match_allowlist(
    folded_text: str, actions: list[Action], seconds: int | None = None
) -> ActionPlan | None:
    """First action whose phrase appears in the transcript → executable plan."""
    for action in actions:
        if not any(_phrase_matches(p, folded_text) for p in action.phrases):
            continue
        argv = interpolate(action.argv, seconds)
        if argv is None:
            continue
        return ActionPlan(argv=argv, label=action.name, source="allowlist")
    return None