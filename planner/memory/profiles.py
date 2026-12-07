"""The user profile: standing facts the agent remembers across sessions.

One row per profile in the `profiles` table (docs/04-data-model.md, section 2.7).
There are no accounts in v1: the front end offers a picker and keeps the chosen id.
The profile stores eligibility flags, never an ID number, a card number, or a birth date.
"""

import json
import re
from typing import get_args

from planner import config
from planner.models import AgeBand, Constraints, EligibilityFlag, StartPlace

FLAGS = set(get_args(EligibilityFlag))
AGE_BANDS = set(get_args(AgeBand))
LIST_FIELDS = ["flags", "interests", "visited", "disliked"]
LIST_UPDATES = [
    "flags", "add_flags", "remove_flags", "interests", "add_interests", "remove_interests",
    "visited", "disliked", "add_visited", "add_disliked",
]
TEXT_LIMIT = 80
MAX_INTERESTS = 20
MAX_ITEMS = 500
# Five or more digits in a row look like an ID, card, or account number, which the profile never keeps.
LONG_NUMBER = re.compile(r"\d[\d\s-]{3,}\d")


class ProfileError(ValueError):
    pass


def empty_profile(profile_id, display_name):
    return {
        "id": profile_id,
        "display_name": display_name,
        "flags": [],
        "age_band": "unknown",
        "home_text": None,
        "home_neighborhood_id": None,
        "interests": [],
        "visited": [],
        "disliked": [],
        "updated_at": None,
    }


def row_to_profile(row):
    profile = dict(row)
    for field in LIST_FIELDS:
        profile[field] = json.loads(profile[field])
    return profile


def get_profile(connection, profile_id):
    row = connection.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if row is None:
        return None
    return row_to_profile(row)


def list_profiles(connection):
    rows = connection.execute("SELECT id, display_name, updated_at FROM profiles ORDER BY display_name")
    return [dict(row) for row in rows]


def check_text(field, value):
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    if len(text) > TEXT_LIMIT:
        raise ProfileError(f"{field} is longer than {TEXT_LIMIT} characters")
    if LONG_NUMBER.search(text):
        raise ProfileError(f"{field} looks like it holds an ID or card number, which the profile never stores")
    return text


def check_flags(flags):
    unknown = sorted(set(flags) - FLAGS)
    if unknown:
        raise ProfileError(f"unknown eligibility flags {unknown}, expected some of {sorted(FLAGS)}")
    return sorted(set(flags))


def check_interests(interests):
    cleaned = []
    for interest in interests:
        text = check_text("interest", interest)
        if text is not None and text.lower() not in [item.lower() for item in cleaned]:
            cleaned.append(text)
    if len(cleaned) > MAX_INTERESTS:
        raise ProfileError(f"at most {MAX_INTERESTS} interests")
    return cleaned


def check_item_ids(field, item_ids):
    cleaned = []
    for item_id in item_ids:
        kind, _, number = str(item_id).partition(":")
        if kind not in ("evt", "ven") or not number.isdigit():
            raise ProfileError(f"{field} holds {item_id!r}; expected ids such as evt:12 or ven:3")
        if item_id not in cleaned:
            cleaned.append(item_id)
    return cleaned[-MAX_ITEMS:]


def check_neighborhood(connection, neighborhood_id):
    if neighborhood_id is None:
        return None
    row = connection.execute("SELECT id FROM neighborhoods WHERE id = ?", (neighborhood_id,)).fetchone()
    if row is None:
        raise ProfileError(f"unknown neighborhood {neighborhood_id!r}")
    return neighborhood_id


def apply_updates(connection, profile, updates):
    """Validate a partial update and merge it into the profile. Lists replace, except add_ and remove_ keys."""
    allowed = {
        "display_name", "flags", "age_band", "home_text", "home_neighborhood_id", "interests",
        "visited", "disliked", "add_flags", "remove_flags", "add_interests", "remove_interests",
        "add_visited", "add_disliked",
    }
    unknown = sorted(set(updates) - allowed)
    if unknown:
        raise ProfileError(f"unknown profile fields {unknown}")
    for field in LIST_UPDATES:
        if field in updates:
            if not isinstance(updates[field], list):
                raise ProfileError(f"{field} must be a list")
            if any(not isinstance(item, str) for item in updates[field]):
                raise ProfileError(f"{field} must contain only strings")
    for field in ("display_name", "age_band", "home_text", "home_neighborhood_id"):
        if field in updates and updates[field] is not None and not isinstance(updates[field], str):
            raise ProfileError(f"{field} must be text")
    merged = dict(profile)
    if "display_name" in updates:
        name = check_text("display_name", updates["display_name"])
        if name is None:
            raise ProfileError("display_name cannot be empty")
        merged["display_name"] = name
    if "age_band" in updates:
        if updates["age_band"] not in AGE_BANDS:
            raise ProfileError(f"age_band must be one of {sorted(AGE_BANDS)}")
        merged["age_band"] = updates["age_band"]
    if "home_text" in updates:
        merged["home_text"] = check_text("home_text", updates["home_text"])
    if "home_neighborhood_id" in updates:
        merged["home_neighborhood_id"] = check_neighborhood(connection, updates["home_neighborhood_id"])
    flags = list(updates.get("flags", merged["flags"]))
    flags = flags + list(updates.get("add_flags", []))
    flags = [flag for flag in flags if flag not in set(updates.get("remove_flags", []))]
    merged["flags"] = check_flags(flags)
    interests = list(updates.get("interests", merged["interests"])) + list(updates.get("add_interests", []))
    removed = {str(item).lower() for item in updates.get("remove_interests", [])}
    merged["interests"] = check_interests([item for item in interests if str(item).lower() not in removed])
    for field in ["visited", "disliked"]:
        items = list(updates.get(field, merged[field])) + list(updates.get("add_" + field, []))
        merged[field] = check_item_ids(field, items)
    return merged


def save_profile(connection, profile_id, updates, display_name=None):
    """Create the profile if needed, apply the updates, and return the stored profile. A display name, given here or
    in the updates, passes the same checks as any other text, so it never holds an ID or card number."""
    if not profile_id or len(profile_id) > 64 or not profile_id.isprintable() or not profile_id.strip():
        raise ProfileError("profile id must be 1 to 64 printable characters")
    if display_name is not None:
        updates = dict(updates)
        updates["display_name"] = display_name
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        profile = get_profile(connection, profile_id)
        if profile is None:
            profile = empty_profile(profile_id, profile_id)
        merged = apply_updates(connection, profile, updates)
        write_profile(connection, merged)
    return get_profile(connection, profile_id)


def write_profile(connection, merged):
    merged["updated_at"] = config.now().isoformat(timespec="seconds")
    values = {field: merged[field] for field in merged}
    for field in LIST_FIELDS:
        values[field] = json.dumps(merged[field], ensure_ascii=False)
    columns = list(values)
    connection.execute(
        f"INSERT INTO profiles ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))}) "
        f"ON CONFLICT (id) DO UPDATE SET {', '.join(c + ' = excluded.' + c for c in columns[1:])}",
        [values[column] for column in columns],
    )


def clear_profile(connection, profile_id):
    """Delete everything stored for a profile. The user can always do this."""
    with connection:
        cursor = connection.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
    return cursor.rowcount == 1


# Constraints hold at most 10 interests of at most 40 characters each (planner/models.py).
SEED_INTERESTS = 10
INTEREST_CHARACTERS = 40


def constraints_from_profile(profile):
    """Starting constraints for a new session: the standing facts, never dates, times, or a budget."""
    interests = [item for item in profile["interests"] if len(item) <= INTEREST_CHARACTERS][:SEED_INTERESTS]
    start = None
    if profile["home_neighborhood_id"] and profile["home_text"]:
        start = StartPlace(text=profile["home_text"], neighborhood_id=profile["home_neighborhood_id"])
    return Constraints(
        eligibility=list(profile["flags"]),
        age_band=profile["age_band"],
        interests=interests,
        start=start,
    )


def remember_profile_facts(connection, profile_id, flags, interests, age_band):
    """Apply facts extracted this turn to the current saved profile, if it still exists."""
    if not flags and not interests and age_band in (None, "unknown"):
        return {}
    with connection:
        # Keep profile deletion and edits from interleaving between the read and write.
        connection.execute("BEGIN IMMEDIATE")
        profile = get_profile(connection, profile_id)
        if profile is None:
            return {}
        updates = {}
        new_flags = sorted(set(flags) - set(profile["flags"]))
        if new_flags:
            updates["add_flags"] = new_flags
        if age_band not in (None, "unknown", profile["age_band"]):
            updates["age_band"] = age_band
        known = {item.lower() for item in profile["interests"]}
        new_interests = [item for item in interests if item.lower() not in known]
        if new_interests:
            updates["add_interests"] = new_interests
        if updates:
            write_profile(connection, apply_updates(connection, profile, updates))
        return updates
