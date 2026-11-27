import os

# Keep a developer's own .env and API keys out of the test run, so tests never reach Gemini.
os.environ["PLANNER_SKIP_DOTENV"] = "1"
for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
    os.environ.pop(name, None)
