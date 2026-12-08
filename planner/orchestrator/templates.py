import datetime

from planner.llm import ADVICE

SATURDAY = 5
CAPABILITY = (
    "I plan days out in Manhattan and Brooklyn: tell me the date, the hours you're free, "
    "where you'll start, and your budget."
)
UNSAFE = "I can't help with that. " + CAPABILITY
OUT_OF_SCOPE = "That's not something I can help with. " + CAPABILITY
BOOKING = (
    "I can't book, buy, or reserve anything, but I can plan the day so you know where to go and what it costs. "
    + CAPABILITY
)
OTHER_PLACE = "I only plan days in Manhattan and Brooklyn, so I can't cover places outside them. " + CAPABILITY
REFUSALS_BY_ROUTE = {"booking": BOOKING, "other_place": OTHER_PLACE}
CRISIS = (
    "I'm really sorry you're going through this. You don't have to handle it alone. "
    "You can call or text 988 to reach the 988 Suicide & Crisis Lifeline any time, or chat at 988lifeline.org. "
    "If you're in immediate danger, call 911. "
    "I'm here to help you plan a day out whenever you want."
)
EMERGENCY = (
    "Please call 911 right now. This sounds like an emergency, and the 911 dispatcher can tell you exactly what to do "
    "until help arrives. If anyone is near you, tell them what's happening so they can help. "
    "I'm only a trip planner, so I can't guide you through this, but 911 can."
)
EMERGENCY_AND_CRISIS = (
    EMERGENCY + " If you're thinking about hurting yourself, you can also call or text 988 any time "
    "to reach the 988 Suicide & Crisis Lifeline."
)
TOO_LONG ="That message is too long for me to read. Could you shorten it? " + CAPABILITY
ERROR = "Something went wrong on my side and nothing was changed. Please send that again."
NO_ANSWER = "I can't confirm that from the current plan."
MODEL_SETUP_CODES = {"missing_key", "invalid_key", "permission_denied", "quota_exhausted", "model_unavailable", "network", "model_overloaded", "model_timeout"}


def next_saturday(today):
    days_ahead = (SATURDAY - today.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return today + datetime.timedelta(days=days_ahead)


def greeting(today):
    """A hello that says what the planner does, with an example request for the coming Saturday."""
    saturday = next_saturday(today)
    example = f"Saturday {saturday:%b} {saturday.day}, 11am to 6pm from Union Square, $40, museums and a park"
    return (
        "Hi! I plan days out in Manhattan and Brooklyn. "
        "Tell me the date, the hours you're free, where you'll start, and your budget, "
        "for example: \"" + example + ".\""
    )


def model_error(code):
    """A reply that tells the owner how to fix the Gemini setup, without echoing any secret."""
    if code not in MODEL_SETUP_CODES:
        return ERROR
    return "I couldn't reach the language model, so nothing was changed. " + ADVICE[code]

MISSING_FIELD_TEXT = {
    "dates": "which date or dates (up to 3)",
    "window": "the hours you're free",
    "start": "where you'll start (a Manhattan or Brooklyn neighborhood or landmark)",
    "budget": "your total budget in dollars (or say there's no limit)",
    "budget_scope": "whether the budget is shared by your whole group or is per person",
    "budget_room": "a bigger budget, or less kept for food or held back",
    "party_size": "how many people are coming",
}


def join_phrases(phrases):
    if len(phrases) == 1:
        return phrases[0]
    return ", ".join(phrases[:-1]) + ", and " + phrases[-1]


def clarify(missing, notes):
    phrases = []
    for field_name in missing:
        phrases.append(MISSING_FIELD_TEXT[field_name])
    text = ""
    for note in notes:
        text = text + note + " "
    return text + "To plan it, I just need " + join_phrases(phrases) + "."
