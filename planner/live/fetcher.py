"""A guarded HTTPS fetcher for live lookups.

Rules: HTTPS only, hosts from a fixed allowlist, every resolved address public (no loopback, private, link-local,
or cloud metadata ranges), redirects re-checked hop by hop, a timeout, a size cap, one retry, and a request budget.
Every network error, including a connection dropped partway through a response, ends as FetchFailed.
No caller passes a URL that came from the model or from a user message.
"""

import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

from planner import config

USER_AGENT = "nyc-activities-planner/0.2 (local planner; live listing and price checks)"
CONNECT_TIMEOUT_SECONDS = 4
READ_TIMEOUT_SECONDS = 8
MAX_REDIRECTS = 3
MAX_BYTES = 6 * 1024 * 1024
RETRY_WAIT_SECONDS = 1
RETRY_STATUS_CODES = {500, 502, 503, 504}
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}
BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata"}


class FetchRefused(Exception):
    """The URL or an address it resolves to is not allowed. Never retried."""


class FetchFailed(Exception):
    def __init__(self, message, http_status=None):
        super().__init__(message)
        self.http_status = http_status


@dataclass
class FetchResult:
    url: str
    http_status: int
    body: bytes
    content_type: str
    fetched_at: str

    def text(self):
        return self.body.decode("utf-8", errors="replace")


def is_public_address(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def resolve(host, port):
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


class SafeFetcher:
    def __init__(self, allowed_hosts, max_requests, session=None, resolver=resolve, sleep=time.sleep):
        self.allowed_hosts = {host.lower() for host in allowed_hosts}
        self.requests_left = max_requests
        self.session = session or requests.Session()
        self.resolver = resolver
        self.sleep = sleep

    def check_url(self, url):
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise FetchRefused("only https is allowed")
        if parts.username or parts.password:
            raise FetchRefused("credentials in a URL are not allowed")
        host = (parts.hostname or "").lower()
        if not host or host in BLOCKED_HOSTNAMES or host not in self.allowed_hosts:
            raise FetchRefused("host " + repr(host) + " is not on the allowlist")
        if parts.port not in (None, 443):
            raise FetchRefused("only port 443 is allowed")
        try:
            ipaddress.ip_address(host)
            raise FetchRefused("literal IP addresses are not allowed")
        except ValueError:
            pass
        try:
            addresses = self.resolver(host, 443)
        except OSError as error:
            raise FetchFailed("could not resolve " + host + ": " + type(error).__name__) from error
        if not addresses:
            raise FetchFailed("no address for " + host)
        for address in addresses:
            if not is_public_address(address):
                raise FetchRefused(host + " resolves to a non-public address")
        return url

    def read_capped(self, response):
        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=65536):
            total = total + len(chunk)
            if total > MAX_BYTES:
                response.close()
                raise FetchFailed("response larger than " + str(MAX_BYTES) + " bytes")
            chunks.append(chunk)
        return b"".join(chunks)

    def one_request(self, url, params):
        if self.requests_left <= 0:
            raise FetchFailed("the live request limit for this turn is used up")
        self.requests_left = self.requests_left - 1
        return self.session.get(
            url,
            params=params,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"},
            timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
            allow_redirects=False,
            stream=True,
        )

    def get_once(self, url, params):
        for _hop in range(MAX_REDIRECTS + 1):
            self.check_url(url)
            response = self.one_request(url, params)
            if response.status_code in REDIRECT_STATUS_CODES:
                location = response.headers.get("Location")
                response.close()
                if not location:
                    raise FetchFailed("redirect without a location", response.status_code)
                url = urljoin(url, location)
                params = None
                continue
            if response.status_code >= 400:
                response.close()
                raise FetchFailed("HTTP " + str(response.status_code), response.status_code)
            body = self.read_capped(response)
            return FetchResult(
                url=url,
                http_status=response.status_code,
                body=body,
                content_type=response.headers.get("Content-Type", ""),
                fetched_at=config.now().isoformat(timespec="seconds"),
            )
        raise FetchFailed("too many redirects")

    def get(self, url, params=None):
        try:
            return self.get_once(url, params)
        except FetchFailed as error:
            if error.http_status not in RETRY_STATUS_CODES:
                raise
        except requests.RequestException:
            pass
        self.sleep(RETRY_WAIT_SECONDS)
        try:
            return self.get_once(url, params)
        except requests.RequestException as error:
            raise FetchFailed(type(error).__name__) from error
