"""Small, bounded HTTP client for the public Checkjebon dataset."""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

LOGGER = logging.getLogger(__name__)
USER_AGENT = "Boodschappenwijzer-Checkjebon-Importer/1.0"
MAX_ATTEMPTS = 3
_DOMAIN_LOCKS: dict[str, threading.Lock] = {}
_DOMAIN_LOCKS_GUARD = threading.Lock()


class FetchError(RuntimeError):
    """Raised when a source cannot be retrieved without bypassing a block."""


def _domain_lock(url: str) -> threading.Lock:
    domain = urlsplit(url).netloc.lower()
    with _DOMAIN_LOCKS_GUARD:
        return _DOMAIN_LOCKS.setdefault(domain, threading.Lock())


def _retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        current_time = now or datetime.now(timezone.utc)
        return max(0.0, (retry_at - current_time).total_seconds())


def _is_html_or_captcha(body: bytes) -> bool:
    preview = body[:4096].lstrip().lower()
    if preview.startswith((b"<!doctype html", b"<html")):
        return True
    return b"captcha" in preview or b"verify you are human" in preview


def fetch_json(
    url: str,
    *,
    opener=urlopen,
    sleep=time.sleep,
    jitter=random.uniform,
    max_attempts: int = MAX_ATTEMPTS,
) -> object:
    """Fetch JSON serially per domain; never retries blocks or challenges."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least one")

    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    last_wait = 0.0
    with _domain_lock(url):
        for attempt in range(max_attempts):
            try:
                with opener(request, timeout=30) as response:
                    status = getattr(response, "status", 200)
                    body = response.read()
                    headers = getattr(response, "headers", {})
            except HTTPError as error:
                if error.code == 403:
                    LOGGER.error("Source returned 403; stopping without retry: %s", url)
                    error.close()
                    raise FetchError("Source blocked the request (HTTP 403)") from error
                if error.code != 429:
                    error.close()
                    raise FetchError(f"Source returned HTTP {error.code}") from error
                headers = error.headers or {}
                error.close()
            except URLError as error:
                raise FetchError(f"Could not retrieve source: {error.reason}") from error
            else:
                if status == 403:
                    LOGGER.error("Source returned 403; stopping without retry: %s", url)
                    raise FetchError("Source blocked the request (HTTP 403)")
                if status == 429:
                    headers = headers or {}
                else:
                    if _is_html_or_captcha(body):
                        LOGGER.error("Source returned HTML or a challenge; stopping: %s", url)
                        raise FetchError("Source returned HTML/captcha instead of JSON")
                    try:
                        return json.loads(body.decode("utf-8-sig"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as error:
                        raise FetchError("Source response was not valid JSON") from error

            if attempt + 1 >= max_attempts:
                raise FetchError("Source kept returning HTTP 429; retries exhausted")

            header_value = headers.get("Retry-After") if headers else None
            requested_wait = _retry_after_seconds(header_value)
            backoff = (5.0 * (2**attempt)) + jitter(0.0, 5.0)
            wait = max(backoff, requested_wait or 0.0, last_wait * 2.0)
            LOGGER.warning("Source returned HTTP 429; retrying after %.1f seconds", wait)
            sleep(wait)
            last_wait = wait

    raise FetchError("Source request failed")