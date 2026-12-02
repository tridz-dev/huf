"""Transport-independent helpers shared by the sync and async clients."""

from __future__ import annotations

import random
import re
import uuid
from urllib.parse import quote
from typing import Any

from . import models
from ._version import API_MAJOR, __version__
from .auth import auth_headers
from .errors import HufVersionError, error_from_response

PREFIX = "/huf/api/v1"
API_VERSION_HEADER = "x-huf-api-version"
USER_AGENT = f"huf-sdk/{__version__}"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_AFTER = 60.0


def build_url(path: str) -> str:
    return f"{PREFIX}{path}"


def seg(value: str) -> str:
    """Percent-encode one path segment so ids cannot alter the route."""
    return quote(str(value), safe="")


def default_headers(api_key: str | None) -> dict[str, str]:
    return {"User-Agent": USER_AGENT, "Accept": "application/json", **auth_headers(api_key)}


def request_headers(method: str, idempotency_key: str | None, json_body: bool,
                    extra: dict[str, str] | None = None) -> dict[str, str]:
    h: dict[str, str] = dict(extra or {})
    if json_body:
        h["Content-Type"] = "application/json"
    if method == "POST":
        # One key per logical call: every retry of this call reuses it.
        h["Idempotency-Key"] = idempotency_key or uuid.uuid4().hex
    return h


def clean_params(params: dict[str, Any] | None) -> dict[str, Any] | None:
    if not params:
        return None
    return {k: v for k, v in params.items() if v is not None} or None


def retry_delay(attempt: int, retry_after: float | None, base: float) -> float:
    if retry_after is not None:
        return min(max(retry_after, 0.0), MAX_RETRY_AFTER)
    return min(base * (2 ** attempt), MAX_RETRY_AFTER) * (0.5 + random.random() / 2)


def check_version(headers: Any) -> None:
    """Raise if the server reports an API major version this SDK does not speak."""
    raw = headers.get(API_VERSION_HEADER)
    if not raw:
        return
    m = re.match(r"v?(\d+)", str(raw))
    if m and int(m.group(1)) != API_MAJOR:
        raise HufVersionError(f"Server API version {raw!r} is not compatible with huf-sdk {__version__} (v{API_MAJOR}).")


def parse_error(status: int, response: Any):
    try:
        body = response.json()
    except Exception:
        body = None
    return error_from_response(status, body, {k.lower(): v for k, v in response.headers.items()})


def unwrap(response: Any) -> Any:
    """Return `data` from a `{data, meta, request_id}` envelope."""
    body = response.json()
    return body.get("data") if isinstance(body, dict) and "data" in body else body


def to_model(cls: type | None, data: Any) -> Any:
    if cls is None or data is None:
        return data
    return cls.model_validate(data)


MODELS = models
