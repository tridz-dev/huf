"""Protected Resource Metadata discovery (RFC 9728, MCP authorization spec 2025-11-25)."""

import pytest
import requests

from huf.ai import mcp_connection_resolver as res
from huf.ai.tests.regression.mcp_auth._fakes import CALLBACK, MCP_URL, PRM_URL

ROOT_PRM = "https://mcp.example.com/.well-known/oauth-protected-resource"


def resolve():
    return res.resolve_mcp_connection(MCP_URL, CALLBACK)


def test_prm_from_www_authenticate_header_is_fetched_first(env):
    env.world(header=True)
    out = resolve()
    assert out["discovery_status"] == "Ready", out
    assert out["resource_metadata_url"] == PRM_URL
    assert env.net.urls()[:2] == [MCP_URL, PRM_URL]
    assert ROOT_PRM not in env.net.urls()


def test_header_url_on_another_host_is_honoured_and_wins_over_well_known(env):
    w = env.world(header=True)
    hosted = "https://other.example.net/prm.json"
    env.net.route("GET", MCP_URL, status=401, headers={"WWW-Authenticate": f'Bearer resource_metadata="{hosted}"'})
    env.net.route("GET", hosted, w.prm)
    out = resolve()
    assert out["resource_metadata_url"] == hosted
    assert PRM_URL not in env.net.urls()


def test_well_known_path_variant_used_when_no_header_metadata(env):
    env.world(header=False)
    out = resolve()
    assert out["discovery_status"] == "Ready"
    assert out["resource_metadata_url"] == PRM_URL
    assert env.net.urls()[:2] == [MCP_URL, PRM_URL]


def test_well_known_root_is_tried_after_path_variant(env):
    w = env.world(header=False)
    env.net.routes.pop(("GET", PRM_URL))
    env.net.route("GET", ROOT_PRM, w.prm)
    out = resolve()
    assert out["resource_metadata_url"] == ROOT_PRM
    assert env.net.urls()[1:3] == [PRM_URL, ROOT_PRM]


def test_header_metadata_404_falls_back_to_well_known(env):
    w = env.world(header=True)
    env.net.routes.pop(("GET", PRM_URL))
    env.net.route("GET", ROOT_PRM, w.prm)
    env.net.route("GET", MCP_URL, status=401,
                  headers={"WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/gone"'})
    assert resolve()["resource_metadata_url"] == ROOT_PRM


def test_bearer_challenge_found_among_several_schemes_case_insensitive(env):
    w = env.world(header=False)
    env.net.route("GET", MCP_URL, status=401, headers={
        "WWW-Authenticate": f'Basic realm="x", bearer resource_metadata="{PRM_URL}"'})
    env.net.routes.pop(("GET", PRM_URL))
    env.net.route("GET", PRM_URL, w.prm)
    assert resolve()["resource_metadata_url"] == PRM_URL


def test_server_answering_200_still_discovers_via_well_known(env):
    env.world(header=False)
    env.net.route("GET", MCP_URL, {"ok": True}, status=200)
    assert resolve()["discovery_status"] == "Ready"


def test_no_prm_anywhere_fails_with_clear_message(env):
    env.world(header=False)
    env.net.routes.pop(("GET", PRM_URL))
    out = resolve()
    assert out["discovery_status"] == "Failed"
    assert "Protected Resource Metadata" in out["discovery_error"]


def test_prm_that_is_not_a_json_object_is_ignored(env):
    env.world(header=True)
    env.net.route("GET", PRM_URL, ["not", "an", "object"])
    assert resolve()["discovery_status"] == "Failed"


def test_prm_without_authorization_servers_fails(env):
    w = env.world()
    w.prm["authorization_servers"] = []
    out = resolve()
    assert out["discovery_status"] == "Failed" and "authorization_servers" in out["discovery_error"]


def test_prm_resource_mismatch_is_rejected(env):
    w = env.world()
    w.prm["resource"] = "https://evil.example.org/mcp"
    out = resolve()
    assert out["discovery_status"] == "Failed" and "mismatch" in out["discovery_error"]
    assert not env.net.requests_for("POST")


def test_prm_resource_trailing_slash_difference_tolerated(env):
    w = env.world()
    w.prm["resource"] = MCP_URL + "/"
    assert resolve()["discovery_status"] == "Ready"


@pytest.mark.parametrize("exc, text", [
    (requests.ConnectionError("refused"), "Could not connect"),
    (requests.Timeout("slow"), "timed out"),
])
def test_probe_transport_errors_are_reported_not_raised(env, exc, text):
    env.world()
    env.net.route("GET", MCP_URL, exc)
    out = resolve()
    assert out["discovery_status"] == "Failed" and text in out["discovery_error"]


def test_www_authenticate_parser_handles_multiple_challenges():
    parsed = res._parse_www_authenticate('Basic realm="x", Bearer error="invalid_token", resource_metadata="https://h/p"')
    assert [c["scheme"] for c in parsed] == ["Basic", "Bearer"]
    assert parsed[1]["resource_metadata"] == "https://h/p" and parsed[1]["error"] == "invalid_token"


def test_oversized_and_garbage_challenge_does_not_crash():
    assert res._parse_www_authenticate("") == []
    res._parse_www_authenticate("Bearer " + "x=" * 5000 + '"unterminated')


@pytest.mark.xfail(strict=True, reason="BUG S3#1: WWW-Authenticate parser splits quoted values containing spaces, "
                   "so scope=\"a b\" (RFC 6750 s3 / RFC 9728 s5.1 challenge) is lost")
def test_challenge_quoted_scope_with_spaces_is_parsed_whole():
    parsed = res._parse_www_authenticate('Bearer error="insufficient_scope", scope="files:read files:write"')
    assert len(parsed) == 1 and parsed[0]["scope"] == "files:read files:write"


@pytest.mark.xfail(strict=True, reason="BUG M1#6 (RFC 9728 s5.1): non-standard `resource` challenge parameter is fetched "
                   "as a metadata URL; only resource_metadata is defined")
def test_challenge_resource_param_is_not_treated_as_metadata_url(env):
    w = env.world(header=False)
    rogue = "https://mcp.example.com/rogue-prm"
    env.net.route("GET", MCP_URL, status=401, headers={"WWW-Authenticate": f'Bearer resource="{rogue}"'})
    env.net.route("GET", rogue, w.prm)
    resolve()
    assert rogue not in env.net.urls()


@pytest.mark.xfail(strict=True, reason="BUG M1#2 (RFC 9728 s3.3 / RFC 3986): resource comparison lowercases the path; "
                   "paths are case-sensitive so /MCP must not match /mcp")
def test_prm_resource_path_case_difference_is_a_mismatch(env):
    w = env.world()
    w.prm["resource"] = "https://mcp.example.com/MCP"
    assert resolve()["discovery_status"] == "Failed"
