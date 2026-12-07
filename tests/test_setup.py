import json

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from planner import config, diagnostics, env, llm
from planner.memory.session import create_session
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    TODAY,
    FakeModel,
    no_embedding,
    patch,
    seeded_store,
    selection,
)


def api_error(code, status, message, reason=None):
    error = {"code": code, "message": message, "status": status}
    if reason:
        error["details"] = [{"reason": reason}]
    if code >= 500:
        return errors.ServerError(code, {"error": error})
    return errors.ClientError(code, {"error": error})


def test_env_file_fills_missing_variables_but_never_overrides_the_shell(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# comment\nGEMINI_API_KEY=from-file\nexport MODEL_MAIN='quoted model'\nMODEL_LITE=lite # trailing\nEMPTY=\nnot a line\n",
        encoding="utf-8",
    )
    environ = {"MODEL_MAIN": "from-shell"}
    applied = env.load_env_file(path, environ)
    assert environ["GEMINI_API_KEY"] == "from-file"
    assert environ["MODEL_MAIN"] == "from-shell"
    assert environ["MODEL_LITE"] == "lite"
    assert "EMPTY" not in environ
    assert set(applied) == {"GEMINI_API_KEY", "MODEL_LITE"}


def test_a_missing_env_file_is_not_an_error(tmp_path):
    assert env.load_env_file(tmp_path / "nothing", {}) == {}


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ('GEMINI_API_KEY="abc123" # my key', "abc123"),
        ("GEMINI_API_KEY='abc123' # my key", "abc123"),
        ("GEMINI_API_KEY=abc123 # my key", "abc123"),
        ("GEMINI_API_KEY=abc123\t# my key", "abc123"),
        ('GEMINI_API_KEY="abc#123"', "abc#123"),
        ("GEMINI_API_KEY=abc#123", "abc#123"),
        ("export GEMINI_API_KEY = abc123", "abc123"),
        ("GEMINI_API_KEY=abc${HOME}123", "abc${HOME}123"),
    ],
)
def test_env_file_values_lose_their_quotes_and_comments_but_are_never_expanded(tmp_path, line, value):
    path = tmp_path / ".env"
    path.write_text(line + "\n", encoding="utf-8")
    environ = {}
    env.load_env_file(path, environ)
    assert environ["GEMINI_API_KEY"] == value


def test_an_env_file_saved_with_a_byte_order_mark_still_sets_its_first_variable(tmp_path):
    path = tmp_path / ".env"
    path.write_text("GEMINI_API_KEY=abc123\n", encoding="utf-8-sig")
    environ = {}
    env.load_env_file(path, environ)
    assert environ == {"GEMINI_API_KEY": "abc123"}


def test_an_empty_shell_variable_does_not_hide_the_key_in_the_env_file(tmp_path, monkeypatch):
    monkeypatch.setattr(env, "loaded_from_file", set())
    monkeypatch.setenv("GEMINI_API_KEY", "")
    path = tmp_path / ".env"
    path.write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
    env.load_env_file(path)
    status = diagnostics.gemini_status()
    assert status["key_configured"] is True
    assert status["key_source"] == ".env"
    assert "problem" not in status


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ValueError("No API key was provided. Please pass a valid API key."), llm.MISSING_KEY),
        (api_error(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.", "API_KEY_INVALID"), llm.INVALID_KEY),
        (api_error(401, "UNAUTHENTICATED", "The API key is missing, invalid, or expired."), llm.INVALID_KEY),
        (api_error(403, "PERMISSION_DENIED", "Permission denied."), llm.PERMISSION_DENIED),
        (api_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded."), llm.QUOTA),
        (api_error(404, "NOT_FOUND", "models/gemini-x is not found."), llm.MODEL_UNAVAILABLE),
        (api_error(503, "UNAVAILABLE", "This model is currently experiencing high demand."), llm.OVERLOADED),
        (api_error(504, "DEADLINE_EXCEEDED", "Deadline expired."), llm.OVERLOADED),
        (api_error(500, "INTERNAL", "Internal error."), llm.SERVICE),
        (httpx.ConnectError("no route"), llm.NETWORK),
        (httpx.ConnectTimeout("no connection in time"), llm.NETWORK),
        (httpx.ReadTimeout("slow"), llm.TIMEOUT),
        (httpx.WriteTimeout("slow"), llm.TIMEOUT),
        (httpx.PoolTimeout("slow"), llm.TIMEOUT),
    ],
)
def test_failures_are_classified_with_advice(error, code):
    assert llm.classify(error) == code
    assert llm.ADVICE[code]


def test_the_client_is_created_lazily_and_a_missing_key_is_reported_by_code():
    client = llm.GeminiClient()
    with pytest.raises(llm.ModelCallFailed) as raised:
        client.generate("hi", diagnostics.Ping, "lite")
    assert raised.value.code == llm.MISSING_KEY


class RejectingModels:
    def __init__(self, error):
        self.error = error
        self.models_tried = []

    def generate_content(self, model, contents, config):
        self.models_tried.append(model)
        raise self.error


class FakeSdk:
    def __init__(self, models):
        self.models = models


def test_an_invalid_key_does_not_retry_on_the_other_tier():
    models = RejectingModels(api_error(400, "INVALID_ARGUMENT", "API key not valid.", "API_KEY_INVALID"))
    client = llm.GeminiClient(client=FakeSdk(models))
    with pytest.raises(llm.ModelCallFailed) as raised:
        client.generate("hi", diagnostics.Ping, "main")
    assert raised.value.code == llm.INVALID_KEY
    assert models.models_tried == [config.MODEL_MAIN]


def test_a_missing_model_falls_back_to_the_other_tier_and_keeps_its_code():
    models = RejectingModels(api_error(404, "NOT_FOUND", "not found"))
    client = llm.GeminiClient(client=FakeSdk(models))
    with pytest.raises(llm.ModelCallFailed) as raised:
        client.generate("hi", diagnostics.Ping, "main")
    assert raised.value.code == llm.MODEL_UNAVAILABLE
    assert models.models_tried == [config.MODEL_MAIN, config.MODEL_LITE]


def test_known_quota_windows_skip_immediate_retries_and_rest_both_models():
    error = api_error(429, "RESOURCE_EXHAUSTED", "Quota exhausted.", "GenerateRequestsPerDayPerProjectPerModel")
    models = RejectingModels(error)
    client = llm.GeminiClient(client=FakeSdk(models), clock=lambda: 1000.0)
    for _ in range(2):
        with pytest.raises(llm.ModelCallFailed) as raised:
            client.generate("hi", diagnostics.Ping, "main")
        assert raised.value.code == llm.QUOTA
    assert models.models_tried == [config.MODEL_MAIN, config.MODEL_LITE]


class OverloadedMain:
    def __init__(self):
        self.models_tried = []

    def generate_content(self, model, contents, config):
        self.models_tried.append(model)
        if model == config_main():
            raise api_error(504, "DEADLINE_EXCEEDED", "Deadline expired.")
        return Response(text='{"ok": true}')


def config_main():
    return config.MODEL_MAIN


def test_an_overloaded_model_is_not_retried_and_is_skipped_for_a_while():
    now = [1000.0]
    models = OverloadedMain()
    client = llm.GeminiClient(client=FakeSdk(models), clock=lambda: now[0])
    assert client.generate("hi", diagnostics.Ping, "main").ok is True
    # One attempt on the overloaded model, then straight to the other tier: no retries of a 504.
    assert models.models_tried == [config.MODEL_MAIN, config.MODEL_LITE]
    client.generate("again", diagnostics.Ping, "main")
    assert models.models_tried[2:] == [config.MODEL_LITE]
    now[0] = now[0] + llm.OVERLOAD_REST_SECONDS + 1
    client.generate("later", diagnostics.Ping, "main")
    assert models.models_tried[3:] == [config.MODEL_MAIN, config.MODEL_LITE]


class TimingOutModels:
    """Answers each schema with a fixed reply, except that the slow models never answer within the client timeout."""

    def __init__(self, replies, slow_models):
        self.replies = replies
        self.slow_models = slow_models
        self.models_tried = []

    def generate_content(self, model, contents, config):
        self.models_tried.append(model)
        if model in self.slow_models:
            raise httpx.ReadTimeout("The read operation timed out")
        return Response(text=json.dumps(self.replies[config.response_json_schema["title"]]))


def planning_replies(ids):
    return {
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(),
        "SelectionResult": selection(ids),
        "ReplyText": {"reply": "Here is your Saturday."},
    }


def test_a_main_model_that_times_out_lets_the_lite_tier_answer_the_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    session_id = create_session(connection)
    models = TimingOutModels(planning_replies(ids), ["main-model"])
    client = llm.GeminiClient(lite_model="lite-model", main_model="main-model", client=FakeSdk(models))
    result = run_turn(connection, session_id, "Saturday from Midtown, $40", client, no_embedding)
    connection.close()
    assert result["outcome"] == "valid_plan"
    # The main model is waited on once, then rests while lite answers the rest of the turn.
    assert models.models_tried.count("main-model") == 1
    assert client.resting("main-model")


def test_a_turn_where_both_tiers_time_out_says_the_model_was_too_slow(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    session_id = create_session(connection)
    models = TimingOutModels(planning_replies(ids), ["main-model", "lite-model"])
    client = llm.GeminiClient(lite_model="lite-model", main_model="main-model", client=FakeSdk(models))
    result = run_turn(connection, session_id, "Saturday from Midtown, $40", client, no_embedding)
    connection.close()
    assert result["outcome"] == "error"
    assert llm.ADVICE[llm.TIMEOUT] in result["reply"]
    assert models.models_tried == ["lite-model", "main-model"]


def test_a_turn_without_a_key_tells_the_owner_how_to_set_it_up(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, _ids = seeded_store(tmp_path / "store.db")
    session_id = create_session(connection)
    result = run_turn(connection, session_id, "Saturday from Midtown, $40", llm.GeminiClient(), no_embedding)
    assert result["outcome"] == "error"
    assert "GEMINI_API_KEY" in result["reply"]
    assert "aistudio.google.com/apikey" in result["reply"]
    connection.close()


def test_a_turn_with_a_failing_model_keeps_the_generic_error():
    from planner.orchestrator import templates

    assert templates.model_error(llm.SERVICE) == templates.ERROR
    assert templates.model_error(None) == templates.ERROR
    assert FakeModel({}).replies == {}


def test_database_status_explains_a_missing_and_an_empty_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    missing = diagnostics.database_status(tmp_path / "none.db")
    assert not missing["ready"]
    assert "planner.ingest.load" in missing["problem"]
    connection, _ids = seeded_store(tmp_path / "store.db")
    connection.close()
    ready = diagnostics.database_status(tmp_path / "store.db")
    assert ready["ready"]
    assert ready["events"] == 10
    assert ready["first_date"] == "2026-12-05"
    assert ready["listings_age_days"] == 7
    assert ready["listings_stale"] is False


def test_health_endpoint_works_without_a_key_and_never_returns_one(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "planner.db")
    from planner.server import app

    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    report = response.json()
    assert report["ok"] is False
    assert report["gemini"]["key_configured"] is False
    assert "GEMINI_API_KEY" in report["gemini"]["problem"]
    assert "problem" in report["database"]


def test_a_cross_origin_page_cannot_make_the_server_call_gemini_for_a_connectivity_check(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "planner.db")
    checks_run = []

    def record_check(client=None):
        checks_run.append(client)
        return {"ok": True, "checks": []}

    monkeypatch.setattr(diagnostics, "connectivity_check", record_check)
    from planner.server import app

    # The request a page on another site sends with fetch(url, {method: "POST", mode: "no-cors"}).
    headers = {"Origin": "https://evil.example", "Content-Type": "text/plain"}
    with TestClient(app) as client:
        response = client.post("/api/diagnostics/connectivity", headers=headers, content=b"")
    assert response.status_code >= 400
    assert checks_run == []


def test_health_reports_where_a_key_came_from_without_echoing_it(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value-123")
    status = diagnostics.gemini_status()
    assert status["key_configured"] is True
    assert status["key_variable"] == "GEMINI_API_KEY"
    assert status["key_source"] == "environment"
    assert "secret-value-123" not in str(status)


class Embedding:
    def __init__(self, values):
        self.values = values


class Response:
    def __init__(self, text=None, embeddings=None):
        self.text = text
        self.embeddings = embeddings


class WorkingModels:
    def generate_content(self, model, contents, config):
        return Response(text='{"ok": true}')

    def embed_content(self, model, contents, config):
        return Response(embeddings=[Embedding([0.1] * config.output_dimensionality)])


def test_connectivity_check_reports_each_call():
    result = diagnostics.connectivity_check(FakeSdk(WorkingModels()), include_live=False)
    assert result["ok"] is True
    assert [check["check"] for check in result["checks"]] == ["generate_main", "generate_lite", "embed"]
    assert result["checks"][2]["dimensions"] == config.EMBED_DIMENSIONS


def test_connectivity_check_without_a_key_makes_no_call():
    result = diagnostics.connectivity_check(include_live=False)
    assert result["ok"] is False
    assert result["checks"][0]["code"] == llm.MISSING_KEY


def test_connectivity_check_reports_quota_exhaustion():
    result = diagnostics.connectivity_check(FakeSdk(RejectingModels(api_error(429, "RESOURCE_EXHAUSTED", "quota"))), include_live=False)
    assert result["ok"] is False
    assert result["checks"][0]["code"] == llm.QUOTA


def test_a_message_body_over_the_request_cap_is_rejected_before_it_is_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "planner.db")
    from planner.server import app

    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json={}).json()["session_id"]
        response = client.post(f"/api/sessions/{session_id}/messages", json={"text": "a" * (config.MAX_REQUEST_CHARS + 1)})
        turns = client.get(f"/api/sessions/{session_id}").json()["turns"]
    assert response.status_code == 422
    assert turns == []
