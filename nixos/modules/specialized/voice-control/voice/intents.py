"""Rule-based intent parsing (German + English) over STT transcripts. Stdlib only.

Wave 1 is deliberately deterministic: no LLM fallback. Every intent maps onto
either a built-in executor (timer, volume) or the declarative actions allowlist
(launch). The transcript text itself never reaches a command line — see
allowlist.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .duration import fold, parse_duration

# Wake words stripped from the transcript start (folded forms).
WAKE_WORDS = ("hey jarvis", "jarvis", "hey computer", "computer", "ncc")

LAUNCH_VERBS = (
    "starte", "start", "offne", "oeffne", "open", "launch", "run",
)

_VOLUME_UP = ("lauter", "laute(r)?", "loud(er)?", "turn it up", "volume up", "hoeher")
_VOLUME_DOWN = ("leiser", "leise(r)?", "quieter", "lower", "turn it down", "volume down")
_MUTE = ("stumm", "mute", "ton aus", "sound aus", "audio aus")
_UNMUTE = ("stumm aus", "unmute", "ton an", "sound an", "audio an", "entstummen")

_TIMER_CANCEL = (
    r"timer (abbrechen|stopp?en?|loeschen|aus|weg)",
    r"(abbrechen|stopp?|cancel|stop) (den |the )?timer",
)

_TIMER_SET = (
    r"(?:stell?e?|setze?|leg|bring|mach|set|start)?\s*(?:mir\s+|uns\s+|a\s+|the\s+|einen?\s+|an?\s+)?timer\s*(?:für|fuer|auf|in|on|to|for|um)?\s*(?P<dur>.+)$",
    r"(?:weck|wake)\s+mich\s+(?:in|after)\s+(?P<dur>.+)$",
)

_LAUNCH_RE = re.compile(
    r"^(?:" + "|".join(LAUNCH_VERBS) + r")\s+(?:bitte\s+|mal\s+|the\s+)?(?P<target>.+)$"
)


@dataclass(frozen=True)
class Intent:
    kind: str  # launch | timer | timer_cancel | volume_up | volume_down | mute | unmute | unknown
    target: str = ""
    seconds: int | None = None
    raw: str = ""


_WAKE_RE = re.compile(
    r"^(?:"
    + "|".join(re.escape(w) for w in sorted(WAKE_WORDS, key=len, reverse=True))
    + r")[,!.?]?\s+",
)


def strip_wake_word(text: str) -> str:
    folded = fold(text).strip()
    match = _WAKE_RE.match(folded)
    if match:
        return folded[match.end() :].strip()
    if folded in WAKE_WORDS:
        return ""
    return folded


def parse(transcript: str) -> Intent:
    """Parse a raw transcript into an Intent. Never raises; unknown → Intent('unknown')."""
    raw = transcript.strip()
    text = strip_wake_word(raw)
    if not text:
        return Intent(kind="unknown", raw=raw)

    # Cancel before set — "timer abbrechen" contains "timer".
    for pattern in _TIMER_CANCEL:
        if re.search(pattern, text):
            return Intent(kind="timer_cancel", raw=raw)

    # Mute/unmute before volume — "ton an/aus" must not read as volume.
    for phrase in _UNMUTE:
        if _contains(text, phrase):
            return Intent(kind="unmute", raw=raw)
    for phrase in _MUTE:
        if _contains(text, phrase):
            return Intent(kind="mute", raw=raw)

    m = _LAUNCH_RE.match(text)
    if m:
        target = m.group("target").strip(" .!?")
        if target:
            return Intent(kind="launch", target=target, raw=raw)

    for pattern in _TIMER_SET:
        m = re.search(pattern, text)
        if m:
            seconds = parse_duration(m.group("dur"))
            if seconds is not None:
                return Intent(kind="timer", seconds=seconds, raw=raw)

    for phrase in _VOLUME_UP:
        if _contains(text, phrase):
            return Intent(kind="volume_up", raw=raw)
    for phrase in _VOLUME_DOWN:
        if _contains(text, phrase):
            return Intent(kind="volume_down", raw=raw)

    return Intent(kind="unknown", raw=raw)


def _contains(text: str, phrase: str) -> bool:
    """Word-ish containment: phrase as folded substring with optional regex groups."""
    if "(" in phrase or "?" in phrase or "|" in phrase:
        return re.search(phrase, text) is not None
    padded = f" {text} "
    return f" {phrase} " in padded or phrase in padded