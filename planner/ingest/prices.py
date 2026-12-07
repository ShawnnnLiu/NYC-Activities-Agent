"""Price evidence read from source text. Only explicit statements count; a missing price never means free."""

import re

# Phrases in which the source itself says the activity costs nothing.
FREE_STATEMENTS = [
    re.compile(r"\bfree and open to (?:the public|all|everyone)\b", re.IGNORECASE),
    re.compile(r"\bfree to the public\b", re.IGNORECASE),
    re.compile(r"\b(?:event|program|class|tour|walk|workshop|admission|entry) is free\b", re.IGNORECASE),
    re.compile(r"\b(?:events|programs|classes|tours|walks|workshops) are free\b", re.IGNORECASE),
    re.compile(r"\bfree of charge\b", re.IGNORECASE),
    re.compile(r"\bfree admission\b", re.IGNORECASE),
]
# Text that makes a free statement conditional or contradicts it.
CONDITIONS = re.compile(
    r"\$\s?\d|\bfee\b|\bfees\b|\bdonation|\bsuggested\b|\bmembers? only\b|\bwith (?:paid )?admission\b|\bticket purchase\b|\bcost(?:s)? \$"
    r"|\b(?:no|not) free\b|\bfree (?:admission |entry )?(?:only |exclusively )?(?:for|to) (?!the public\b|everyone\b|all(?: visitors)?\b)",
    re.IGNORECASE,
)
SNIPPET_CHARS = 100


def stated_free(text):
    """Return the source's own words saying it is free, or None when the text does not say so without conditions."""
    if not text or CONDITIONS.search(text):
        return None
    for pattern in FREE_STATEMENTS:
        match = pattern.search(text)
        if match is not None:
            return sentence_around(text, match.start(), match.end())
    return None


def sentence_around(text, start, end):
    """The sentence holding text[start:end], cut at a word boundary when it is long."""
    sentence_start = max(text.rfind(". ", 0, start), text.rfind("; ", 0, start))
    sentence_start = 0 if sentence_start == -1 else sentence_start + 2
    sentence_end = len(text)
    for mark in (". ", "; ", "! "):
        position = text.find(mark, end)
        if position != -1:
            sentence_end = min(sentence_end, position + 1)
    sentence = text[sentence_start:sentence_end].strip()
    if len(sentence) <= SNIPPET_CHARS:
        return sentence
    head = text[max(sentence_start, start - 20):end + 20]
    words = head.split(" ")
    if len(words) > 2:
        words = words[1:-1]
    return "..." + " ".join(words).strip() + "..."


CLOCK_RANGE = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")
WEEKDAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def clock_minutes(text):
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


def parse_range(text):
    """'10:30-17:30' to (630, 1050); 'closed' to None."""
    text = text.strip().lower()
    if text == "closed":
        return None
    match = CLOCK_RANGE.match(text)
    if match is None:
        raise ValueError("bad hours " + repr(text))
    open_min = int(match.group(1)) * 60 + int(match.group(2))
    close_min = int(match.group(3)) * 60 + int(match.group(4))
    if close_min <= open_min:
        raise ValueError("closing time before opening time in " + repr(text))
    return open_min, close_min


def parse_weekly_hours(text):
    """'mon 10:00-17:00; tue closed' to {0: (600, 1020)}. Every weekday must be listed."""
    hours = {}
    seen = set()
    for part in text.split(";"):
        name, _, value = part.strip().partition(" ")
        if name not in WEEKDAY_NAMES:
            raise ValueError("bad weekday " + repr(name))
        seen.add(name)
        times = parse_range(value)
        if times is not None:
            hours[WEEKDAY_NAMES.index(name)] = times
    if seen != set(WEEKDAY_NAMES):
        raise ValueError("hours must list all seven weekdays: " + repr(text))
    return hours


def parse_exceptions(text):
    """'2026-12-24 10:30-16:00; 2026-12-25 closed' to {'2026-12-24': (630, 960), '2026-12-25': None}."""
    exceptions = {}
    if not text or not text.strip():
        return exceptions
    for part in text.split(";"):
        day, _, value = part.strip().partition(" ")
        exceptions[day] = parse_range(value)
    return exceptions


def parse_weekdays(text):
    if not text or not text.strip():
        return None
    numbers = []
    for name in text.split(","):
        numbers.append(WEEKDAY_NAMES.index(name.strip().lower()))
    return numbers
