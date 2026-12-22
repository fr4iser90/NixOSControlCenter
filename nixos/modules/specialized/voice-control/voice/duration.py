"""German/English duration parsing → integer seconds. Stdlib only.

Handles the phrases a voice timer actually produces:
    "1 stunde"        → 3600
    "90 minuten"      → 5400
    "eine stunde"     → 3600
    "halbe stunde"    → 1800
    "1,5 stunden"     → 5400
    "2 tag"           → 172800
    "half an hour"    → 1800
    "1 hour 30 minutes" → 5400

Umlauts are folded (stünde → stunde) so whisper transcripts without special
characters still parse. Values are capped at MAX_TIMER_SECONDS and rounded to
whole seconds; anything <= 0 or unparseable is None.
"""

from __future__ import annotations

import re

from .config import MAX_TIMER_SECONDS

_FOLD_MAP = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss", "Á": "a", "É": "e"})

# unit word (folded) → seconds per unit
_UNITS = {
    "sekunde": 1,
    "sekunden": 1,
    "sec": 1,
    "secs": 1,
    "second": 1,
    "seconds": 1,
    "s": 1,
    "minute": 60,
    "minutes": 60,
    "minuten": 60,
    "min": 60,
    "m": 60,
    "stunde": 3600,
    "stunden": 3600,
    "hour": 3600,
    "hours": 3600,
    "h": 3600,
    "tag": 86400,
    "tage": 86400,
    "day": 86400,
    "days": 86400,
}

_NUM_WORDS = {
    # German
    "null": 0, "ein": 1, "eine": 1, "eins": 1, "einer": 1, "zwei": 2, "drei": 3,
    "vier": 4, "fuenf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
    "zehn": 10, "elf": 11, "zwoelf": 12, "dreizehn": 13, "vierzehn": 14,
    "fuenfzehn": 15, "sechzehn": 16, "siebzehn": 17, "achtzehn": 18, "neunzehn": 19,
    "zwanzig": 20, "dreissig": 30, "vierzig": 40, "fuenfzig": 50,
    "sechzig": 60, "siebzig": 70, "achtzig": 80, "neunzig": 90, "hundert": 100,
    # English
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

# "a"/"an"/"halbe"/"halb"/"half" → 0.5 of the following unit
_HALF_WORDS = {"a", "an", "halbe", "halb", "half"}

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")


def fold(text: str) -> str:
    """Lowercase + umlaut-fold + strip punctuation for matching."""
    return text.lower().translate(_FOLD_MAP)


def _number(token: str) -> float | None:
    token = token.replace(",", ".")
    if token in _NUM_WORDS:
        return float(_NUM_WORDS[token])
    try:
        return float(token)
    except ValueError:
        return None


def parse_duration(text: str) -> int | None:
    """Sum every '<number> <unit>' pair found in ``text`` → seconds or None."""
    folded = fold(text)
    # A leading minus ("für -5 minuten") is a mis-transcription, not a duration —
    # the tokenizer would drop the sign and silently flip it positive.
    if re.search(r"-[\s]*[0-9]", folded):
        return None
    tokens = _TOKEN_RE.findall(folded)
    if not tokens:
        return None

    total = 0.0
    i = 0
    found = False
    while i < len(tokens):
        token = tokens[i]
        if token in _HALF_WORDS and i + 1 < len(tokens):
            unit = tokens[i + 1]
            if unit in _UNITS:
                total += 0.5 * _UNITS[unit]
                found = True
                i += 2
                continue
        value = _number(token)
        if value is None and i + 1 < len(tokens):
            # "einsig"? no — only plain number words and digits count as values
            value = None
        if value is not None and i + 1 < len(tokens) and tokens[i + 1] in _UNITS:
            total += value * _UNITS[tokens[i + 1]]
            found = True
            i += 2
            continue
        i += 1

    if not found or total <= 0:
        return None
    seconds = int(round(total))
    return min(seconds, MAX_TIMER_SECONDS)


def humanize_seconds(seconds: int) -> str:
    """German short label for TTS/notifications — '1 Stunde', '90 Minuten'."""
    if seconds % 86400 == 0 and seconds >= 86400:
        n = seconds // 86400
        return f"{n} {'Tag' if n == 1 else 'Tage'}"
    if seconds % 3600 == 0 and seconds >= 3600:
        n = seconds // 3600
        return f"{n} {'Stunde' if n == 1 else 'Stunden'}"
    if seconds % 60 == 0 and seconds >= 60:
        n = seconds // 60
        return f"{n} {'Minute' if n == 1 else 'Minuten'}"
    return f"{seconds} {'Sekunde' if seconds == 1 else 'Sekunden'}"