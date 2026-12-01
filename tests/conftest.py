import os

# Keep a developer's own .env and API keys out of the test run, so tests never reach Gemini.
os.environ["PLANNER_SKIP_DOTENV"] = "1"
for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
    os.environ.pop(name, None)
os.environ["PLANNER_LIVE_LOOKUP"] = "0"

import pytest
import requests


@pytest.fixture(autouse=True)
def no_real_http(monkeypatch):
    """Tests use fakes for every live request. A real one fails loudly instead of reaching the internet."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to make a real HTTP request")

    monkeypatch.setattr(requests.Session, "request", refuse)
