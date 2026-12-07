"""How the user's words are matched to listings: the places they insist on, and the things they like.

A place such as "the Met" or "MoMA" is matched against every listing in the store, not just one date's candidates,
so the answer never depends on what happens to be open that day. Names are tried from the most exact rule to the
loosest, and a looser rule is used only when no listing matches a stricter one:

1. Exactly the words of the title, after a short name is expanded to the full one ("the Met" is "Metropolitan
   Museum of Art"), so "the 9/11 Memorial Museum" is the museum and not the 9/11 Memorial beside it.
2. Whole words of the title, in any order. A title can also sit inside the phrase, as "Wollman Rink" does in "ice
   skating at Wollman Rink".
3. Each word starts a title word, in order, so "the Guggen" still finds the Guggenheim.
4. Words of the listing's description, for an activity rather than a place, such as "ice skating", which a rink
   described with "skates" offers too.

A phrase that names several listings is met by any one of them, so the plan needs only one.

An interest such as "holiday markets" is looser: a stop serves it when any of its words names the stop's title or
kind, and a listing that is not a stop counts as one for it only when every word does, its description included.
"""

import re
from dataclasses import dataclass

from planner.memory.knowledge import listed_places
from planner.orchestrator.formatting import activity_key, kind_text

FILLER_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with"}
NICKNAMES = {
    "met": "metropolitan museum of art",
    "met museum": "metropolitan museum of art",
    "moma": "museum of modern art",
    "amnh": "american museum of natural history",
    "momath": "national museum of mathematics",
}
MIN_TITLE_WORDS_INSIDE_PHRASE = 2
LETTERS = re.compile(r"[a-z]+")
INTEREST_FILLER_WORDS = {"and", "the", "for", "with", "from"}
MIN_SHARED_STEM = 5
MATCH_RULES = ("exact", "title", "word_starts", "description")


@dataclass(frozen=True)
class ListedPlace:
    title: str
    words: str
    venue: bool


def word_stem(word):
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def content_words(text):
    words = []
    for word in activity_key(text).split():
        if word not in FILLER_WORDS:
            words.append(word)
    return words


def stems(words):
    found = set()
    for word in words:
        found.add(word_stem(word))
    return found


def wanted_words(phrase):
    words = content_words(phrase)
    full_name = NICKNAMES.get(" ".join(words))
    if full_name is None:
        return words
    return content_words(full_name)


def all_in(words, pool):
    for word in words:
        if word_stem(word) not in pool:
            return False
    return True


def names_exactly(wanted, title_words):
    return stems(wanted) == stems(title_words)


def names_by_whole_words(wanted, title_words):
    if all_in(wanted, stems(title_words)):
        return True
    return len(title_words) >= MIN_TITLE_WORDS_INSIDE_PHRASE and all_in(title_words, stems(wanted))


def names_by_word_starts(wanted, title_words):
    for start in range(len(title_words) - len(wanted) + 1):
        matched = True
        for offset, word in enumerate(wanted):
            if not title_words[start + offset].startswith(word):
                matched = False
                break
        if matched:
            return True
    return False


def names_by_description(wanted, place):
    """Every word of the phrase is a word of the listing, perhaps with another ending, so "skating" finds "skates".
    Two words that only share a beginning, such as "Rockettes" and "Rockefeller", are not the same word here."""
    roots = set()
    for word in content_words(place.title + " " + place.words):
        roots.add(word_root(word))
    for word in wanted:
        if word_root(word) not in roots:
            return False
    return True


def meets_rule(rule, wanted, place):
    if rule == "exact":
        return names_exactly(wanted, content_words(place.title))
    if rule == "title":
        return names_by_whole_words(wanted, content_words(place.title))
    if rule == "word_starts":
        return names_by_word_starts(wanted, content_words(place.title))
    return names_by_description(wanted, place)


def places_named(wanted, listed):
    if not wanted:
        return []
    for rule in MATCH_RULES:
        found = []
        seen = set()
        for place in listed:
            key = activity_key(place.title)
            if key not in seen and meets_rule(rule, wanted, place):
                found.append(place)
                seen.add(key)
        if found:
            return found
    return []


def store_places(connection):
    places = []
    for title, words, venue in listed_places(connection):
        places.append(ListedPlace(title=title, words=words, venue=venue))
    return places


def resolve_named_places(phrases, listed):
    """For each phrase, the listings it names, by the strictest rule any listing meets."""
    resolved = {}
    for phrase in phrases:
        resolved[phrase] = places_named(wanted_words(phrase), listed)
    return resolved


def named_keys(named_places):
    keys = set()
    for places in named_places.values():
        for place in places:
            keys.add(activity_key(place.title))
    return keys


def must_do_groups(named_places, candidates):
    """For each place the user insisted on that is among the candidates, the candidates that are it. Any one of a
    group meets the request, so the optimizer counts each group once."""
    groups = []
    for places in named_places.values():
        keys = set()
        for place in places:
            keys.add(activity_key(place.title))
        ids = set()
        for candidate in candidates:
            if activity_key(candidate.title) in keys:
                ids.add(candidate.candidate_id)
        if ids and ids not in groups:
            groups.append(ids)
    frozen = []
    for ids in groups:
        frozen.append(frozenset(ids))
    return frozen


def must_do_ids(named_places, candidates):
    """Candidates that are one of the places the user insisted on."""
    ids = set()
    for group in must_do_groups(named_places, candidates):
        ids.update(group)
    return ids


def word_root(word):
    """A word without its common endings, so "skating", "skates", and "skate" share the root "skat"."""
    if len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
    else:
        word = word_stem(word)
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def words_match(first, second):
    """The same word, a plural of it, another ending of it, or two forms sharing a long stem, such as "history" and
    "historic"."""
    if word_root(first) == word_root(second):
        return True
    first = word_stem(first)
    second = word_stem(second)
    shared = 0
    while shared < len(first) and shared < len(second) and first[shared] == second[shared]:
        shared = shared + 1
    return shared >= MIN_SHARED_STEM


def meaningful_words(text):
    words = []
    for word in LETTERS.findall(text.lower()):
        if len(word) >= 3 and word not in INTEREST_FILLER_WORDS:
            words.append(word)
    return words


def names_any_word(interest, text):
    stop_words = meaningful_words(text)
    for wanted in meaningful_words(interest):
        for word in stop_words:
            if words_match(wanted, word):
                return True
    return False


def names_every_word(interest, text):
    wanted_list = meaningful_words(interest)
    if not wanted_list:
        return False
    listing_words = meaningful_words(text)
    for wanted in wanted_list:
        found = False
        for word in listing_words:
            if words_match(wanted, word):
                found = True
                break
        if not found:
            return False
    return True


def names_interest(option, interest):
    return names_any_word(interest, option.title + " " + kind_text(option.category))
