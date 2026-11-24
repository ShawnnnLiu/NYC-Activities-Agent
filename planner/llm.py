import logging
import time

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from planner import config

RETRY_WAIT_SECONDS = [1, 2]
TRANSPORT_ERRORS = (errors.APIError, httpx.HTTPError)

logger = logging.getLogger(__name__)


class ModelCallFailed(RuntimeError):
    pass


class ModelOutputInvalid(RuntimeError):
    pass


def describe(error):
    if isinstance(error, errors.APIError):
        return f"{error.code} {error.status}"
    return type(error).__name__


def is_retryable(error):
    return error.code == 429 or error.code >= 500


def generation_config(schema):
    return types.GenerateContentConfig(
        temperature=0.0,
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
        thinking_config=types.ThinkingConfig(thinking_level="minimal"),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


class GeminiClient:
    def __init__(self, lite_model=config.MODEL_LITE, main_model=config.MODEL_MAIN, client=None):
        self.models = {"lite": lite_model, "main": main_model}
        if client is None:
            timeout_ms = config.MODEL_TIMEOUT_SECONDS * 1000
            client = genai.Client(http_options=types.HttpOptions(timeout=timeout_ms))
        self.client = client

    def other_tier(self, tier):
        if tier == "lite":
            return "main"
        return "lite"

    def request_text(self, model, prompt, schema):
        settings = generation_config(schema)
        for wait_seconds in RETRY_WAIT_SECONDS + [None]:
            try:
                response = self.client.models.generate_content(model=model, contents=prompt, config=settings)
                return response.text or ""
            except errors.APIError as error:
                if not is_retryable(error) or wait_seconds is None:
                    raise
                time.sleep(wait_seconds)
        return ""

    def text_with_fallback(self, prompt, schema, tier):
        try:
            return self.request_text(self.models[tier], prompt, schema)
        except TRANSPORT_ERRORS as error:
            logger.warning("%s failed with %s, trying the %s tier", self.models[tier], describe(error), self.other_tier(tier))
        try:
            return self.request_text(self.models[self.other_tier(tier)], prompt, schema)
        except TRANSPORT_ERRORS as error:
            raise ModelCallFailed(describe(error)) from error

    def generate(self, prompt, schema, tier):
        text = self.text_with_fallback(prompt, schema, tier)
        try:
            return schema.model_validate_json(text)
        except ValidationError as error:
            raise ModelOutputInvalid(str(error)[:300]) from error
