from planner.llm import ADVICE

CAPABILITY = (
    "I plan days out in Manhattan and Brooklyn: tell me the date, the hours you're free, "
    "where you'll start, and your budget."
)
UNSAFE = "I can't help with that. " + CAPABILITY
OUT_OF_SCOPE = (
    "That's outside what I can do. I recommend activities in Manhattan and Brooklyn and never book or buy anything. "
    + CAPABILITY
)
TOO_LONG = "That message is too long for me to read. Could you shorten it? " + CAPABILITY
ERROR = "Something went wrong on my side and nothing was changed. Please send that again."
NO_ANSWER = "I can't confirm that from the current plan."
MODEL_SETUP_CODES = {"missing_key", "invalid_key", "permission_denied", "quota_exhausted", "model_unavailable", "network", "model_overloaded", "model_timeout"}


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
