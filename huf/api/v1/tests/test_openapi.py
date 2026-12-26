"""OpenAPI generation tests (bench-less)."""

import json
import os
from pathlib import Path

import pytest

from huf.api.v1 import registry
from huf.api.v1.openapi import get_openapi_spec

SNAPSHOT = Path(__file__).parent / "openapi_snapshot.json"


def test_spec_validates_as_openapi_31():
	validator = pytest.importorskip("openapi_spec_validator")
	spec = get_openapi_spec()
	assert spec["openapi"].startswith("3.1")
	validator.validate(spec)


def test_spec_lists_every_registry_route():
	spec = get_openapi_spec()
	for route in registry.ROUTES:
		op = spec["paths"][f"/huf/api/v1{route.openapi_path}"][route.method.lower()]
		assert op["operationId"] == route.operation_id
		assert "responses" in op


def test_operation_ids_are_unique():
	spec = get_openapi_spec()
	ids = [op["operationId"] for item in spec["paths"].values() for op in item.values()]
	assert len(ids) == len(set(ids))


def test_scopes_and_security_are_documented():
	spec = get_openapi_spec()
	paths = spec["paths"]
	assert paths["/huf/api/v1/ping"]["get"]["security"] == []
	assert paths["/huf/api/v1/openapi.json"]["get"]["security"] == []
	agents = paths["/huf/api/v1/agents"]["get"]
	assert agents["x-huf-scope"] == "agents:read"
	assert {"ApiKeyAuth": []} in agents["security"]
	assert "x-huf-scope" not in paths["/huf/api/v1/me"]["get"]


def test_path_params_declared():
	op = get_openapi_spec()["paths"]["/huf/api/v1/conversations/{conversation_id}/messages"]["get"]
	assert [p["name"] for p in op["parameters"]] == ["conversation_id"]


def test_responses_stream_variant_and_request_body():
	op = get_openapi_spec()["paths"]["/huf/api/v1/responses"]["post"]
	assert "text/event-stream" in op["responses"]["200"]["content"]
	assert op["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith(
		"CreateResponseRequest"
	)


def test_all_schema_refs_resolve():
	spec = get_openapi_spec()
	schemas = spec["components"]["schemas"]
	text = json.dumps(spec)
	import re

	for name in set(re.findall(r'"#/components/schemas/([A-Za-z0-9_]+)"', text)):
		assert name in schemas, name


def test_spec_exposes_no_secrets_and_is_deterministic():
	text = json.dumps(get_openapi_spec(), sort_keys=True)
	assert "hashed_secret" not in text
	assert "huf_sk_" not in text
	assert text == json.dumps(get_openapi_spec(), sort_keys=True)


def test_snapshot_matches():
	"""Regenerate with HUF_UPDATE_SNAPSHOTS=1 when the API surface changes on purpose."""
	rendered = json.dumps(get_openapi_spec(), indent=2, sort_keys=True) + "\n"
	if os.environ.get("HUF_UPDATE_SNAPSHOTS") == "1":
		SNAPSHOT.write_text(rendered)
	assert SNAPSHOT.exists(), "snapshot missing; run with HUF_UPDATE_SNAPSHOTS=1"
	assert SNAPSHOT.read_text() == rendered
