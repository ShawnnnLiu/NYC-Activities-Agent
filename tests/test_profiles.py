import pytest

from planner import config, db
from planner.ingest import load
from planner.memory import profiles


@pytest.fixture
def connection(tmp_path):
    connection = db.connect(tmp_path / "planner.db")
    db.create_schema(connection)
    with connection:
        load.upsert_all(connection, "neighborhoods", load.NEIGHBORHOOD_COLUMNS, load.neighborhood_rows(config.CURATED_DIR))
    return connection


def test_a_new_profile_is_created_and_read_back(connection):
    saved = profiles.save_profile(connection, "p1", {"flags": ["student", "idnyc"], "interests": ["jazz", "Jazz", "art"]}, "Kany")
    assert saved["display_name"] == "Kany"
    assert saved["flags"] == ["idnyc", "student"]
    assert saved["interests"] == ["jazz", "art"]
    assert profiles.get_profile(connection, "p1")["flags"] == ["idnyc", "student"]
    assert profiles.list_profiles(connection)[0]["id"] == "p1"


def test_updates_merge_into_the_stored_profile(connection):
    profiles.save_profile(connection, "p1", {"flags": ["student"], "interests": ["jazz"]})
    updated = profiles.save_profile(connection, "p1", {
        "add_flags": ["library_card"], "remove_interests": ["JAZZ"], "add_interests": ["parks"],
        "add_visited": ["ven:3", "ven:3", "evt:9"], "home_neighborhood_id": "bk-01", "age_band": "21_plus",
    })
    assert updated["flags"] == ["library_card", "student"]
    assert updated["interests"] == ["parks"]
    assert updated["visited"] == ["ven:3", "evt:9"]
    assert updated["home_neighborhood_id"] == "bk-01"
    assert updated["age_band"] == "21_plus"


@pytest.mark.parametrize("updates, message", [
    ({"flags": ["veteran"]}, "unknown eligibility flags"),
    ({"age_band": "30"}, "age_band"),
    ({"home_text": "card 1234 5678 9012 3456"}, "ID or card number"),
    ({"add_interests": ["my IDNYC is 12345678"]}, "ID or card number"),
    ({"home_neighborhood_id": "qn-01"}, "unknown neighborhood"),
    ({"add_visited": ["museum"]}, "evt:12 or ven:3"),
    ({"password": "x"}, "unknown profile fields"),
])
def test_bad_updates_are_rejected_and_nothing_is_stored(connection, updates, message):
    with pytest.raises(profiles.ProfileError, match=message):
        profiles.save_profile(connection, "p1", updates)
    assert profiles.get_profile(connection, "p1") is None


def test_a_profile_can_be_cleared(connection):
    profiles.save_profile(connection, "p1", {"flags": ["student"]})
    assert profiles.clear_profile(connection, "p1") is True
    assert profiles.get_profile(connection, "p1") is None
    assert profiles.clear_profile(connection, "p1") is False
