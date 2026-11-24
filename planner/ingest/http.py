import time

import requests

USER_AGENT = "nyc-activities-planner/0.1 (course project ingest)"
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 6
FIRST_WAIT_SECONDS = 2


def wait_before_retry(response, wait_seconds):
    retry_after = None
    if response is not None:
        retry_after = response.headers.get("Retry-After")
    if retry_after and retry_after.isdigit():
        time.sleep(int(retry_after))
    else:
        time.sleep(wait_seconds)


def get_json(url, params=None):
    wait_seconds = FIRST_WAIT_SECONDS
    headers = {"User-Agent": USER_AGENT}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        is_last_attempt = attempt == MAX_ATTEMPTS
        try:
            response = requests.get(url, params=params, headers=headers, timeout=60)
        except (requests.ConnectionError, requests.Timeout):
            if is_last_attempt:
                raise
            wait_before_retry(None, wait_seconds)
            wait_seconds = wait_seconds * 2
            continue
        if response.status_code in RETRY_STATUS_CODES and not is_last_attempt:
            wait_before_retry(response, wait_seconds)
            wait_seconds = wait_seconds * 2
            continue
        response.raise_for_status()
        return response.json()
