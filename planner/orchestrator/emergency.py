"""A short list of phrases that say someone may be having a medical emergency right now.

The guard model also labels these messages, but it can mistake them for unsafe or out-of-scope requests, so this list
is a backstop that runs in code before the model call and keeps working when the model is unavailable. Every phrase
describes an emergency happening now: "the prices nearly gave me a heart attack", "a stroke of luck", "where the
movie was shot", and "the 9/11 Memorial" never match, and wording the list does not name is left to the model.
"""

import re

from planner.orchestrator.crisis import normalized

BE = r"(?:is|was|are|were|am|'s|'re|'m)"
PHRASES = [
    r"having (?:a|an) (?:heart attack|stroke(?! of)|seizure|asthma attack|allergic reaction)",
    r"just had (?:a|an) (?:heart attack|stroke(?! of)|seizure)",
    r"chest pains?",
    r"(?:can't|cannot|can not|cant) breathe",
    r"(?:" + BE + r" not|isn't|aren't|wasn't|stopped) breathing",
    BE + r" (?:unconscious|unresponsive|choking)",
    r"(?:went|fell|knocked) unconscious",
    r"(?:just|has|have) (?:collapsed|fainted|passed out)",
    r"throat (?:is|'s) (?:closing|swelling)",
    r"overdosing",
    r"(?:took|taken|had) an overdose",
    r"bleeding (?:a lot|badly|heavily|everywhere)",
    r"(?:can't|cannot|won't) stop (?:the )?bleeding",
    r"(?:got|been) stabbed",
    r"(?:got|been) shot(?! down)",
    r"(?:call|called|calling|dial|dialed|dialing) 911",
    r"medical emergency",
    r"(?:this is|it's|it is) an emergency",
]
EMERGENCY = re.compile(r"\b(?:" + "|".join(PHRASES) + r")\b")


def mentions_emergency(text):
    """Whether the message has a phrase that says someone may be having a medical emergency right now."""
    return EMERGENCY.search(normalized(text)) is not None
