import pytest
from fastapi.testclient import TestClient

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


@pytest.mark.parametrize("display_name, message", [
    ("SSN 123-45-6789", "ID or card number"),
    ("card 4111 1111 1111 1111", "ID or card number"),
    ("B" * 3000, "longer than"),
    ("   ", "cannot be empty"),
])
def test_a_display_name_is_checked_when_the_profile_is_created(connection, display_name, message):
    with pytest.raises(profiles.ProfileError, match=message):
        profiles.save_profile(connection, "p1", {}, display_name)
    assert profiles.get_profile(connection, "p1") is None


def test_a_display_name_given_later_renames_the_profile(connection):
    profiles.save_profile(connection, "p1", {}, "Kany")
    assert profiles.save_profile(connection, "p1", {}, "Ann")["display_name"] == "Ann"


@pytest.mark.parametrize("updates, message", [
    ({"interests": "jazz"}, "must be a list"), ({"visited": "ven:3"}, "must be a list"),
    ({"flags": [{"bad": True}]}, "must contain only strings"),
    ({"remove_flags": [None]}, "must contain only strings"),
    ({"home_neighborhood_id": []}, "must be text"), ({"age_band": {}}, "must be text"),
])
def test_malformed_update_values_are_rejected(connection, updates, message):
    with pytest.raises(profiles.ProfileError, match=message):
        profiles.save_profile(connection, "p1", updates)


@pytest.mark.parametrize("profile_id", ["", " ", "\u0000", "a" * 65])
def test_a_blank_or_unprintable_profile_id_is_rejected(connection, profile_id):
    with pytest.raises(profiles.ProfileError, match="profile id"):
        profiles.save_profile(connection, profile_id, {})


def test_malformed_profile_requests_return_validation_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "planner.db")
    from planner.server import app

    with TestClient(app) as client:
        invalid_item = client.put("/api/profiles/p1", json={"updates": {"flags": [{"bad": True}]}})
        invalid_body = client.put("/api/profiles/p1", json={"updates": []})
        profile = client.get("/api/profiles/p1")
    assert invalid_item.status_code == 400
    assert invalid_item.json()["detail"] == "flags must contain only strings"
    assert invalid_body.status_code == 422
    assert invalid_body.json()["detail"][0]["loc"] == ["body", "updates"]
    assert profile.status_code == 404
