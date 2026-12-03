"""Minimal HTTP client for the HUF v1 API (stdlib only). Used by spike activities."""

import json
import os
import urllib.request

BASE = os.environ.get("HUF_BASE_URL", "http://127.0.0.1:8110").rstrip("/")
SITE = os.environ.get("HUF_SITE", "huf.localhost")


def call(method: str, path: str, body: dict | None = None, idem: str | None = None) -> dict:
	headers = {
		"Host": SITE,
		"X-Huf-Api-Key": os.environ["HUF_API_KEY"],
		"Content-Type": "application/json",
	}
	if idem:
		headers["Idempotency-Key"] = idem
	data = json.dumps(body).encode() if body is not None else None
	req = urllib.request.Request(f"{BASE}/huf/api/v1{path}", data=data, method=method, headers=headers)
	with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
		return json.loads(resp.read().decode())
