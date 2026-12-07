import logging
import os
import time

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from planner import config

RETRY_WAIT_SECONDS = [1, 2]
TRANSPORT_ERRORS = (errors.APIError, httpx.HTTPError)

logger = logging.getLogger(__name__)

# Failure codes shared by the planner, the health checks, and the doctor command.
MISSING_KEY = "missing_key"
INVALID_KEY = "invalid_key"
PERMISSION_DENIED = "permission_denied"
QUOTA = "quota_exhausted"
MODEL_UNAVAILABLE = "model_unavailable"
NETWORK = "network"
SERVICE = "service_error"
OVERLOADED = "model_overloaded"
TIMEOUT = "model_timeout"
BAD_REQUEST = "bad_request"
# After a 503, a 504, or no answer within the client timeout, a model is skipped for this long and the other tier answers instead.
OVERLOAD_REST_SECONDS = 300
MINUTE_QUOTA_REST_SECONDS = 60
DAILY_QUOTA_REST_SECONDS = 900

KEY_PAGE = "https://aistudio.google.com/apikey"
ADVICE = {
    MISSING_KEY: "No Gemini API key is set. Create one at " + KEY_PAGE + " and put it in .env as GEMINI_API_KEY=..., then restart the server.",
    INVALID_KEY: "Gemini rejected the API key. Check GEMINI_API_KEY in .env (or GOOGLE_API_KEY, which wins when both are set) against " + KEY_PAGE + ".",
    PERMISSION_DENIED: "The API key is not allowed to use this model. Check the key's project and restrictions at " + KEY_PAGE + ".",
    QUOTA: "The Gemini quota or rate limit for this key is used up. Wait a minute, or check the limits for your project in Google AI Studio.",
    MODEL_UNAVAILABLE: "The configured model is not available to this key. Set MODEL_MAIN, MODEL_LITE, or MODEL_EMBED in .env to a model listed at https://ai.google.dev/gemini-api/docs/models.",
    NETWORK: "The Gemini API could not be reached. Check the internet connection, proxy, or firewall.",
    SERVICE: "The Gemini API returned a server error. Try again shortly.",
    OVERLOADED: "The model is overloaded at Google right now (HTTP 503 or 504). The planner uses the other model tier meanwhile; try again later, or set MODEL_MAIN or MODEL_LITE in .env to another model.",
    TIMEOUT: "The model did not answer within " + str(config.MODEL_TIMEOUT_SECONDS) + " seconds, which usually means it is overloaded at Google or the connection is slow. Try again shortly, or set MODEL_MAIN or MODEL_LITE in .env to another model.",
    BAD_REQUEST: "The Gemini API rejected the request settings for this model.",
}


class ModelCallFailed(RuntimeError):
    def __init__(self, message, code=SERVICE):
        super().__init__(message)
        self.code = code


class ModelOutputInvalid(RuntimeError):
    code = "invalid_output"


def configured_key_name(environ=None):
    if environ is None:
        environ = os.environ
    for name in config.API_KEY_NAMES:
        if environ.get(name):
            return name
    return None


def error_text(error):
    parts = [str(getattr(error, "status", "") or ""), str(getattr(error, "message", "") or ""), str(getattr(error, "details", "") or "")]
    return " ".join(parts).lower()


def classify(error):
    """Map an exception from the SDK or the transport to one failure code."""
    if isinstance(error, ModelCallFailed):
        return error.code
    if isinstance(error, ValueError) and "api key" in str(error).lower():
        return MISSING_KEY
    # A connect timeout means the API was never reached. Any other timeout means it was reached but did not answer in time.
    if isinstance(error, httpx.ConnectTimeout):
        return NETWORK
    if isinstance(error, httpx.TimeoutException):
        return TIMEOUT
    if isinstance(error, (httpx.NetworkError, httpx.ProxyError)):
        return NETWORK
    if isinstance(error, errors.APIError):
        text = error_text(error)
        if error.code == 401 or "api_key_invalid" in text or "api key not valid" in text or "api key expired" in text:
            return INVALID_KEY
        if error.code == 403:
            return PERMISSION_DENIED
        if error.code == 429 or "resource_exhausted" in text:
            return QUOTA
        if error.code == 404:
            return MODEL_UNAVAILABLE
        if error.code in (503, 504):
            return OVERLOADED
        if error.code >= 500:
            return SERVICE
        return BAD_REQUEST
    if isinstance(error, httpx.HTTPError):
        return NETWORK
    return SERVICE


def describe(error):
    if isinstance(error, errors.APIError):
        return f"{error.code} {error.status}"
    return type(error).__name__


def is_retryable(error):
    """A rate limit or a plain server error is worth a short retry. An overloaded model (503) or a timeout (504) is not:
    each attempt can take the full timeout, so the other tier is asked instead."""
    return error.code in (429, 500) and not quota_rest(error)


def quota_rest(error):
    if not isinstance(error, errors.APIError) or error.code != 429:
        return 0
    details = error_text(error)
    if "perday" in details:
        return DAILY_QUOTA_REST_SECONDS
    if "perminute" in details:
        return MINUTE_QUOTA_REST_SECONDS
    return 0


def generation_config(schema):
    return types.GenerateContentConfig(
        temperature=0.0,
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
        thinking_config=types.ThinkingConfig(thinking_level="minimal"),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


def new_client():
    if configured_key_name() is None:
        raise ModelCallFailed("no API key", MISSING_KEY)
    timeout_ms = config.MODEL_TIMEOUT_SECONDS * 1000
    try:
        return genai.Client(http_options=types.HttpOptions(timeout=timeout_ms))
    except ValueError as error:
        raise ModelCallFailed("no API key", MISSING_KEY) from error


class GeminiClient:
    """Creates the SDK client on first use, so the server starts and the health check works without a key."""

    def __init__(self, lite_model=config.MODEL_LITE, main_model=config.MODEL_MAIN, client=None, clock=time.monotonic):
        self.models = {"lite": lite_model, "main": main_model}
        self._client = client
        self.clock = clock
        self.resting_until = {}
        self.rest_error = {}

    def resting(self, model):
        return self.clock() < self.resting_until.get(model, 0)

    @property
    def client(self):
        if self._client is None:
            self._client = new_client()
        return self._client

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
        order = dict.fromkeys((self.models[tier], self.models[self.other_tier(tier)]))
        last_failure = None
        for model in order:
            if self.resting(model):
                last_failure = last_failure or self.rest_error[model]
                continue
            try:
                return self.request_text(model, prompt, schema)
            except TRANSPORT_ERRORS as error:
                code = classify(error)
                last_failure = ModelCallFailed(describe(error), code)
                if code in (INVALID_KEY, PERMISSION_DENIED, NETWORK):
                    raise last_failure from error
                rest = OVERLOAD_REST_SECONDS if code in (OVERLOADED, TIMEOUT) else quota_rest(error)
                if rest:
                    self.rest_error[model] = last_failure
                    self.resting_until[model] = self.clock() + rest
                logger.warning("%s failed with %s", model, describe(error))
        raise last_failure

    def generate(self, prompt, schema, tier):
        text = self.text_with_fallback(prompt, schema, tier)
        try:
            return schema.model_validate_json(text)
        except ValidationError as error:
            raise ModelOutputInvalid(str(error)[:300]) from error
