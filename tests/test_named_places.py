"""Which listings a place the user names stands for, and how those places stay on the model's shortlist."""

import pytest

from planner.config import PROMPT_CANDIDATES_PER_CATEGORY
from planner.orchestrator.matching import ListedPlace, named_keys, resolve_named_places
from planner.orchestrator.selection import prompt_candidates
from tests.test_scheduler import candidate

NYC_TITLES = [
    "The Museum of Modern Art (MoMA)",
    "National Museum of Mathematics (MoMath)",
    "The Metropolitan Museum of Art",
    "The Met Cloisters",
    "MetLife Building",
    "American Museum of Natural History",
    "Whitney Museum of American Art",
    "Solomon R. Guggenheim Museum",
    "Union Square Holiday Market",
    "Herald Holiday Fair",
    "Wollman Rink",
    "9/11 Memorial",
    "9/11 Memorial Museum",
    "Brooklyn Museum",
    "Brooklyn Children's Museum",
    "The Rink at Bryant Park Winter Village",
    "Holiday Shops at Bryant Park Winter Village",
]


def listed(titles):
    places = []
    for title in titles:
        places.append(ListedPlace(title=title, words=title, venue=True))
    return places


def titles_of(places):
    titles = []
    for place in places:
        titles.append(place.title)
    return titles


def titles_named(phrase, titles=NYC_TITLES):
    return titles_of(resolve_named_places([phrase], listed(titles))[phrase])


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("MoMA", ["The Museum of Modern Art (MoMA)"]),
        ("the Museum of Modern Art", ["The Museum of Modern Art (MoMA)"]),
        ("MoMath", ["National Museum of Mathematics (MoMath)"]),
        ("the Met", ["The Metropolitan Museum of Art"]),
        ("the Met Cloisters", ["The Met Cloisters"]),
        ("AMNH", ["American Museum of Natural History"]),
        ("the Natural History Museum", ["American Museum of Natural History"]),
        ("the Whitney", ["Whitney Museum of American Art"]),
        ("the Guggenheim", ["Solomon R. Guggenheim Museum"]),
        ("holiday markets", ["Union Square Holiday Market"]),
        ("ice skating at Wollman Rink", ["Wollman Rink"]),
        ("Wollman Rink", ["Wollman Rink"]),
        ("the Metropolitan", ["The Metropolitan Museum of Art"]),
        ("the Guggen", ["Solomon R. Guggenheim Museum"]),
        ("the 9/11 Memorial Museum", ["9/11 Memorial Museum"]),
        ("the 9/11 Memorial", ["9/11 Memorial"]),
        ("the Brooklyn Museum", ["Brooklyn Museum"]),
        ("Bryant Park", ["The Rink at Bryant Park Winter Village", "Holiday Shops at Bryant Park Winter Village"]),
        ("the Frick", []),
    ],
)
def test_a_named_place_matches_the_listing_the_user_means(phrase, expected):
    assert titles_named(phrase) == expected


def test_a_title_written_with_an_ampersand_is_still_named():
    assert titles_named("the 9/11 Memorial Museum", ["9/11 Memorial & Museum"]) == ["9/11 Memorial & Museum"]


def test_a_description_word_that_only_shares_a_beginning_is_not_a_match():
    places = [ListedPlace(title="Rockefeller Center Christmas Tree Lighting", words="festival The Rockefeller Center tree is lit.", venue=False)]
    assert resolve_named_places(["the Rockettes"], places)["the Rockettes"] == []


def test_a_one_word_title_inside_a_longer_name_is_too_weak_a_match():
    assert titles_named("the Met museum", ["Met"]) == []


def test_a_place_is_matched_by_its_description_only_when_no_title_names_it():
    places = [
        ListedPlace(title="Wollman Rink", words="Wollman Rink outdoors Central Park's skating rink. The ice closes briefly.", venue=True),
        ListedPlace(title="The Rink at Bryant Park", words="outdoors New York's only free-admission outdoor ice rink. Bring your own skates or rent them.", venue=True),
        ListedPlace(title="Ice Cream Social", words="Ice Cream Social market food", venue=False),
    ]
    resolved = resolve_named_places(["ice skating", "Ice Cream Social"], places)
    assert titles_of(resolved["ice skating"]) == ["Wollman Rink", "The Rink at Bryant Park"]
    assert titles_of(resolved["Ice Cream Social"]) == ["Ice Cream Social"]


def museums(count):
    found = []
    for number in range(count):
        found.append(candidate("ven:" + str(number), "open", 600, 1080, 90, category="museum", title="Museum " + str(number)))
    return found


def museum_count(shortlist):
    count = 0
    for item in shortlist:
        if item.category == "museum":
            count = count + 1
    return count


def test_a_named_museum_beyond_the_category_cap_is_kept_first():
    ranked = museums(PROMPT_CANDIDATES_PER_CATEGORY + 4)
    named = candidate("ven:911", "open", 540, 1140, 90, category="museum", title="9/11 Memorial & Museum")
    places = resolve_named_places(["the 9/11 Memorial Museum"], listed(["Museum 1", "9/11 Memorial & Museum"]))
    shortlist = prompt_candidates([*ranked, named], None, named_keys(places))
    assert shortlist[0].candidate_id == "ven:911"
    assert museum_count(shortlist) == PROMPT_CANDIDATES_PER_CATEGORY


def test_without_a_named_place_the_cap_is_unchanged():
    ranked = museums(PROMPT_CANDIDATES_PER_CATEGORY + 4)
    named = candidate("ven:911", "open", 540, 1140, 90, category="museum", title="9/11 Memorial & Museum")
    shortlist = prompt_candidates([*ranked, named], None)
    assert "9/11 Memorial & Museum" not in titles_of(shortlist)
    assert len(shortlist) == PROMPT_CANDIDATES_PER_CATEGORY
