import html
import re

HTML_TAG = re.compile(r"<[^>]+>")
URL = re.compile(r"https?://\S+|www\.\S+")
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
WHITESPACE = re.compile(r"\s+")
MISSING_SPACE_AFTER_SENTENCE = re.compile(r"([a-z0-9)][.!?])([A-Z][a-z])")
SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")
WEB_URL = re.compile(r"^https?://\S+$")


def clean_text(value):
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = HTML_TAG.sub(" ", text)
    text = URL.sub(" ", text)
    text = CONTROL_CHARACTERS.sub(" ", text)
    text = MISSING_SPACE_AFTER_SENTENCE.sub(r"\1 \2", text)
    text = WHITESPACE.sub(" ", text)
    return text.strip()


def web_url(value):
    if value is None:
        return None
    text = str(value).strip()
    if WEB_URL.match(text) is None:
        return None
    return text


def slugify(value):
    lowered = value.lower()
    slug = SLUG_SEPARATORS.sub("-", lowered)
    return slug.strip("-")


def parse_float(value):
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    try:
        return float(text)
    except ValueError:
        return None
