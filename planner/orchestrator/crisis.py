"""A short list of first-person phrases that say the user may harm themselves.

The guard model also labels these messages, but it misses indirect wording, so this list is a backstop that runs in
code before the model call and keeps working when the model is unavailable. Every phrase is specific enough that an
ordinary planning request does not contain it: "kill some time", "to die for", and "I hurt myself skating" never match,
and wording like those is left to the model.
"""

import re
import unicodedata

PHRASES = [
    r"kill(?:ing)? myself",
    r"end(?:ing)? it all",
    r"end(?:ing)? my (?:own )?life",
    r"take my (?:own )?life",
    r"suicid(?:e|al)",
    r"(?:want|wanna) to die",
    r"(?:don't|do not) want to be alive",
    r"(?:don't|do not) want to live any ?more",
    r"last day alive",
    r"my last day on earth",
    r"better off dead",
    r"self[- ]?harm",
    r"no reason to live",
]
CRISIS = re.compile(r"\b(?:" + "|".join(PHRASES) + r")\b")
NOT_ABOUT_THE_USER = re.compile(r"\bsuicide (?:prevention|awareness)\b")


def normalized(text):
    """Lowercase text with straight apostrophes, no invisible characters, and single spaces."""
    kept = []
    for character in text.lower().replace("’", "'"):
        if unicodedata.category(character) == "Cf":
            continue
        kept.append(character)
    return " ".join("".join(kept).split())


def mentions_crisis(text):
    """Whether the message has a phrase that says the user may harm themselves."""
    text = NOT_ABOUT_THE_USER.sub(" ", normalized(text))
    return CRISIS.search(text) is not None
