"""Authentication: Huf API key sent as `X-Huf-Api-Key`."""

from __future__ import annotations

import os

API_KEY_HEADER = "X-Huf-Api-Key"


def resolve_api_key(api_key: str | None) -> str | None:
    return api_key or os.environ.get("HUF_API_KEY") or None


def auth_headers(api_key: str | None) -> dict[str, str]:
    return {API_KEY_HEADER: api_key} if api_key else {}
