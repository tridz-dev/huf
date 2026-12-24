# ruff: noqa: S101
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from huf.ai.external import oauth
from huf.ai.external.oauth import (
	API_SCOPES,
	api_challenge_header,
	api_metadata_url,
	api_resource_url,
	build_api_metadata,
	build_metadata,
	challenge_header,
	metadata_url,
	resource_url,
)

BASE = "https://huf.example.com/"


def test_urls_have_no_double_slash():
	assert resource_url(BASE) == "https://huf.example.com/api/method/huf.ai.external.gateway.mcp"
	assert metadata_url(BASE).startswith("https://huf.example.com/api/method/")


def test_challenge_points_at_metadata():
	assert challenge_header(BASE) == f'Bearer resource_metadata="{metadata_url(BASE)}"'


def test_metadata_shape():
	doc = build_metadata(BASE, ["all"])
	assert doc["resource"] == resource_url(BASE)
	assert doc["authorization_servers"] == ["https://huf.example.com"]
	assert doc["bearer_methods_supported"] == ["header"]
	assert doc["scopes_supported"] == ["all"]
	assert "scopes_supported" not in build_metadata(BASE)


def test_api_metadata_describes_the_v1_endpoint():
	doc = build_api_metadata(BASE)
	assert doc["resource"] == api_resource_url(BASE) == "https://huf.example.com/huf/api/v1/mcp"
	assert doc["authorization_servers"] == ["https://huf.example.com"]
	assert doc["scopes_supported"] == list(API_SCOPES)
	assert set(doc) <= oauth._PUBLIC_METADATA_KEYS


def test_api_scopes_are_huf_scopes_and_cover_what_the_endpoint_checks():
	from huf.ai.external.skill_methods import REQUIRED_SCOPES
	from huf.ai.external.targets import RUN_SCOPES
	from huf.api.v1.scopes import ALLOWED_SCOPES

	assert "all" not in API_SCOPES
	assert set(API_SCOPES) <= ALLOWED_SCOPES
	assert {*REQUIRED_SCOPES, *RUN_SCOPES.values()} <= set(API_SCOPES)


def test_api_challenge_names_metadata_and_scopes():
	header = api_challenge_header(BASE)
	assert header == f'Bearer resource_metadata="{api_metadata_url(BASE)}", scope="{" ".join(API_SCOPES)}"'
	assert api_challenge_header(BASE, "insufficient_scope").startswith('Bearer error="insufficient_scope", ')


def _challenge(path, status, user="Guest"):
	"""Run the hook; return the resulting status and the WWW-Authenticate value, if any."""
	headers = {}
	fake = SimpleNamespace(
		session=SimpleNamespace(user=user),
		utils=SimpleNamespace(get_url=lambda: BASE),
		local=SimpleNamespace(response_headers=SimpleNamespace(set=headers.__setitem__)),
	)
	response = SimpleNamespace(status_code=status)
	with patch.object(oauth, "frappe", fake):
		oauth.add_auth_challenge(response=response, request=SimpleNamespace(path=path))
	return response.status_code, headers.get("WWW-Authenticate")


@pytest.mark.parametrize(
	"path,status,expected",
	[
		("/huf/api/v1/mcp", 401, (401, api_challenge_header(BASE))),
		("/huf/api/v1/mcp/", 401, (401, api_challenge_header(BASE))),
		("/huf/api/v1/mcp", 403, (403, None)),
		("/huf/api/v1/mcp", 200, (200, None)),
		("/huf/api/v1/agents", 401, (401, None)),
		(oauth.RESOURCE_PATH, 401, (401, challenge_header(BASE))),
		(oauth.RESOURCE_PATH, 403, (401, challenge_header(BASE))),
	],
)
def test_challenge_per_endpoint(path, status, expected):
	assert _challenge(path, status) == expected
