"""Response helpers, 429 envelope and rate-limit dispatch (bench-less)."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from huf.api.v1 import router
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import ApiError, RateLimitError
from huf.api.v1.responses import (
	API_VERSION_HEADER,
	deprecation_headers,
	normalize_limit,
	paginated_response,
	version_headers,
)


def test_version_header():
	assert version_headers() == {API_VERSION_HEADER: "v1"}
	assert API_VERSION_HEADER == "X-Huf-Api-Version"


def test_deprecation_headers():
	h = deprecation_headers("Wed, 01 Jul 2027 00:00:00 GMT", link="https://docs.example/migrate")
	assert h["Deprecation"] == "true"
	assert h["Sunset"] == "Wed, 01 Jul 2027 00:00:00 GMT"
	assert h["Link"] == '<https://docs.example/migrate>; rel="deprecation"'
	assert "Link" not in deprecation_headers("x")


def test_pagination_envelope_and_limit_clamping():
	assert paginated_response([1], 10, "c2") == {"items": [1], "limit": 10, "next_cursor": "c2"}
	assert paginated_response([], 10)["next_cursor"] is None
	assert normalize_limit(None) == 50
	assert normalize_limit("abc") == 50
	assert normalize_limit(0) == 1
	assert normalize_limit(-5) == 1
	assert normalize_limit(10_000) == 200
	assert normalize_limit("25") == 25


# Rendering needs the real frappe `BaseRenderer`; under the bench-less stub it is a MagicMock.
needs_frappe = pytest.mark.skipif(
	not isinstance(router.BaseRenderer, type), reason="requires real frappe (run on a bench)"
)


def _ctx(**kw):
	kw.setdefault("auth_mode", AuthMode.API_KEY)
	return RequestContext(user="a@example.com", **kw)


def test_api_key_request_is_limited_per_key_with_custom_limit():
	with patch.object(router, "_hit_rate_limit") as hit:
		router._enforce_rate_limit(_ctx(credential_id="k1", credential_rate_limit=7), True)
	hit.assert_called_once_with("huf-api-v1-key:k1", 7, ip_based=False)


@pytest.mark.parametrize("configured", [None, 0, -1, "x"])
def test_api_key_limit_falls_back_to_default(configured):
	with patch.object(router, "_hit_rate_limit") as hit:
		router._enforce_rate_limit(_ctx(credential_id="k1", credential_rate_limit=configured), True)
	assert hit.call_args.args[1] == router.DEFAULT_KEY_RATE_LIMIT_PER_MINUTE


@pytest.mark.parametrize("configured,expected", [(None, None), (0, None), ("x", None), (9, 9)])
def test_oauth_request_is_limited_per_token(configured, expected):
	ctx = _ctx(auth_mode=AuthMode.OAUTH, credential_id="tok1")
	with (
		patch.object(router.frappe, "conf", {"huf_api_v1_oauth_rate_limit_per_minute": configured}),
		patch.object(router, "_hit_rate_limit") as hit,
	):
		router._enforce_rate_limit(ctx, True)
	hit.assert_called_once_with(
		"huf-api-v1-oauth:tok1", expected or router.DEFAULT_KEY_RATE_LIMIT_PER_MINUTE, ip_based=False
	)


def test_unauthenticated_route_limited_per_ip():
	ctx = RequestContext(user="Guest", auth_mode=AuthMode.SESSION)
	with patch.object(router, "_hit_rate_limit") as hit:
		router._enforce_rate_limit(ctx, False)
	hit.assert_called_once_with(
		"huf-api-v1-ip", router.UNAUTHENTICATED_IP_RATE_LIMIT_PER_MINUTE, ip_based=True
	)


def test_session_authenticated_request_not_limited():
	ctx = RequestContext(user="a@example.com", auth_mode=AuthMode.SESSION)
	with patch.object(router, "_hit_rate_limit") as hit:
		router._enforce_rate_limit(ctx, True)
	hit.assert_not_called()


def _render(ctx, endpoint, requires_auth, rate_limit_side_effect=None):
	r = router.ApiV1Router.__new__(router.ApiV1Router)
	r.path = f"huf/api/v1/{endpoint}"
	r._build_context = MagicMock(return_value=ctx)
	r.build_response = MagicMock(
		side_effect=lambda body, headers=None, http_status_code=200: (body, headers, http_status_code)
	)
	with (
		patch.object(router.frappe, "form_dict", {"endpoint": endpoint}),
		patch.object(router.frappe, "session", SimpleNamespace(user=ctx.user)),
		patch.object(router, "_match_route", return_value=(lambda c: {"ok": 1}, requires_auth)),
		patch.object(router, "_hit_rate_limit", side_effect=rate_limit_side_effect),
		patch.object(router.registry, "match", return_value=None),
	):
		return r.render()


@needs_frappe
def test_429_uses_standard_envelope_and_retry_after():
	ctx = _ctx(credential_id="k1")
	body, headers, status = _render(ctx, "agents", True, RateLimitError(retry_after=42))
	payload = json.loads(body)
	assert status == 429
	assert payload["error"]["code"] == "rate_limited"
	assert set(payload["error"]) == {"code", "message", "request_id"}
	assert headers["Retry-After"] == "42"
	assert headers["X-Huf-Api-Version"] == "v1"


@needs_frappe
def test_success_response_carries_version_header_and_envelope():
	ctx = RequestContext(user="a@example.com", auth_mode=AuthMode.SESSION)
	body, headers, status = _render(ctx, "agents", True)
	assert status == 200
	assert json.loads(body)["data"] == {"ok": 1}
	assert headers["X-Huf-Api-Version"] == "v1"
	assert "Retry-After" not in headers


@needs_frappe
def test_unknown_endpoint_is_404_with_version_header():
	r = router.ApiV1Router.__new__(router.ApiV1Router)
	r.path = "huf/api/v1/nope"
	r.build_response = MagicMock(
		side_effect=lambda body, headers=None, http_status_code=200: (body, headers, http_status_code)
	)
	with patch.object(router.frappe, "form_dict", {"endpoint": "nope"}):
		body, headers, status = r.render()
	assert status == 404
	assert json.loads(body)["error"]["code"] == "not_found"
	assert headers["X-Huf-Api-Version"] == "v1"


@needs_frappe
def test_openapi_route_renders_raw_document_without_envelope():
	r = router.ApiV1Router.__new__(router.ApiV1Router)
	r.path = "huf/api/v1/openapi.json"
	ctx = RequestContext(user="Guest", auth_mode=AuthMode.SESSION)
	r._build_context = MagicMock(return_value=ctx)
	r.build_response = MagicMock(
		side_effect=lambda body, headers=None, http_status_code=200: (body, headers, http_status_code)
	)
	with (
		patch.object(router.frappe, "form_dict", {"endpoint": "openapi.json"}),
		patch.object(router.frappe, "request", None),
		patch.object(router, "_hit_rate_limit"),
	):
		body, headers, status = r.render()
	doc = json.loads(body)
	assert status == 200
	assert doc["openapi"].startswith("3.1")
	assert "data" not in doc


def test_rate_limit_error_is_api_error_with_default_retry_after():
	err = RateLimitError()
	assert isinstance(err, ApiError)
	assert err.status_code == 429
	assert err.retry_after == 60
