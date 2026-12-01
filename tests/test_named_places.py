"""A place the user names stays on the model's shortlist, even when the per-category cap would cut it."""
from planner.config import PROMPT_CANDIDATES_PER_CATEGORY
from planner.orchestrator.selection import named_in, prompt_candidates
from tests.test_scheduler import candidate


def museums(count):
    return [candidate(f"ven:{number}", "open", 600, 1080, 90, category="museum", title=f"Museum {number}") for number in range(count)]


def test_a_named_museum_beyond_the_category_cap_is_kept_first():
    ranked = museums(PROMPT_CANDIDATES_PER_CATEGORY + 4)
    named = candidate("ven:911", "open", 540, 1140, 90, category="museum", title="9/11 Memorial & Museum")
    shortlist = prompt_candidates([*ranked, named], None, ["the 9/11 Memorial Museum"])
    assert shortlist[0].candidate_id == "ven:911"
    # The named museum takes one of the category's places, so the cap still holds.
    assert sum(item.category == "museum" for item in shortlist) == PROMPT_CANDIDATES_PER_CATEGORY


def test_without_a_named_place_the_cap_is_unchanged():
    ranked = museums(PROMPT_CANDIDATES_PER_CATEGORY + 4)
    named = candidate("ven:911", "open", 540, 1140, 90, category="museum", title="9/11 Memorial & Museum")
    shortlist = prompt_candidates([*ranked, named], None)
    assert "ven:911" not in [item.candidate_id for item in shortlist]
    assert len(shortlist) == PROMPT_CANDIDATES_PER_CATEGORY


def test_names_match_in_either_direction():
    assert named_in(["the 9/11 Memorial Museum"], "9/11 Memorial & Museum")
    assert named_in(["ice skating at Wollman Rink"], "Wollman Rink")
    assert named_in(["Wollman Rink"], "Wollman Rink")
    assert not named_in(["ice skating"], "Wollman Rink")
    # A one-word title inside a longer request is too weak a match.
    assert not named_in(["the Met museum"], "Met")
    assert not named_in([], "Wollman Rink")
