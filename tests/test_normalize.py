from planner.ingest.normalize import clean_text, parse_float, slugify


def test_clean_text_strips_markup_urls_and_control_characters():
    raw = "<p>Free&nbsp;tour</p>\x07 see https://example.org/x for   details"
    assert clean_text(raw) == "Free tour see for details"


def test_clean_text_adds_missing_space_between_sentences():
    assert clean_text("on Saturdays!This class meets") == "on Saturdays! This class meets"


def test_clean_text_keeps_abbreviations():
    assert clean_text("The U.S. Open") == "The U.S. Open"


def test_clean_text_handles_none():
    assert clean_text(None) == ""


def test_slugify():
    assert slugify("Manhattan/Upper East Side") == "manhattan-upper-east-side"


def test_parse_float():
    assert parse_float(" 40.77 ") == 40.77
    assert parse_float("") is None
    assert parse_float("north") is None
    assert parse_float(None) is None
