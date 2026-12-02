import json

import httpx
import pytest

from huf_sdk import NotFoundError, PermissionDeniedError, models

from .conftest import json_resp


def test_list_filters_sent_none_dropped(make):
    c, rec = make(json_resp({"items": [{"id": "s1"}], "limit": 5}))
    out = c.skills.list(limit=5, q="x")
    assert isinstance(out, models.SkillList) and out.items[0].id == "s1"
    req = rec.requests[0]
    assert req.url.path == "/huf/api/v1/skills"
    assert dict(req.url.params) == {"limit": "5", "q": "x"}


def test_get_encodes_path_id(make):
    c, rec = make(json_resp({"id": "a/b"}))
    c.tools.get("a/b ?")
    assert "/tools/a%2Fb%20%3F" in str(rec.requests[0].url)


def test_catalogue_is_get_only(make):
    c, rec = make(json_resp({"items": []}))
    for ns in (c.flows, c.gateways, c.mcp_servers, c.procedures, c.providers, c.skills, c.tools):
        ns.list()
    assert {r.method for r in rec.requests} == {"GET"}


def test_permission_denied_maps(make):
    r = httpx.Response(403, json={"error": {"code": "forbidden", "message": "no"}},
                       headers={"X-Huf-Api-Version": "v1"})
    c, _ = make(r, max_retries=0)
    with pytest.raises(PermissionDeniedError):
        c.providers.list()


def test_not_found_maps(make):
    r = httpx.Response(404, json={"error": {"code": "not_found", "message": "no"}},
                       headers={"X-Huf-Api-Version": "v1"})
    c, _ = make(r)
    with pytest.raises(NotFoundError):
        c.flows.get("zz")


def test_knowledge_flow_bodies_and_idempotency(make):
    c, rec = make(json_resp({"id": "k"}))
    c.knowledge.create("Docs", scope="Global")
    c.knowledge.start_import("k", "url", {"url": "https://e"})
    c.knowledge.search("k", "hello", top_k=3)
    c.knowledge.cancel_import("imp")
    bodies = [json.loads(r.content) if r.content else None for r in rec.requests]
    assert bodies[0] == {"source_name": "Docs", "scope": "Global"}
    assert bodies[1] == {"source_kind": "url", "config": {"url": "https://e"}}
    assert bodies[2] == {"query": "hello", "top_k": 3}
    assert all(r.headers["Idempotency-Key"] for r in rec.requests)
    assert len({r.headers["Idempotency-Key"] for r in rec.requests}) == 4


def test_config_plan_apply_payload(make):
    c, rec = make(json_resp({"ok": True, "dry_run": True, "items": [], "summary": {"create": 1}}))
    plan = c.config.plan(yaml="kind: Agent", atomic=True, dry_run=True)
    assert plan.summary == {"create": 1}
    c.config.apply(manifests=[{"kind": "Agent"}])
    assert rec.requests[0].url.path.endswith("/config/plan")
    assert json.loads(rec.requests[0].content) == {"yaml": "kind: Agent", "atomic": True, "dry_run": True}
    assert rec.requests[1].url.path.endswith("/config/apply")


def test_monitoring_and_device(make):
    c, rec = make(json_resp({"items": [], "limit": 1}))
    c.monitoring.failed_runs(window_hours=6)
    assert rec.requests[0].url.params["window_hours"] == "6"
    c, rec = make(json_resp({"api_key": "k", "key_id": "i"}))
    tok = c.device_auth.token("dc")
    assert tok.api_key == "k" and json.loads(rec.requests[0].content) == {"device_code": "dc"}
    c.device_auth.lookup("ABCD")
    assert rec.requests[1].url.params["user_code"] == "ABCD"


@pytest.mark.asyncio
async def test_async_catalogue(amake):
    c, rec = amake(json_resp({"items": [{"id": "f"}]}))
    out = await c.flows.list(status="Active")
    assert out.items[0].id == "f" and rec.requests[0].url.params["status"] == "Active"
    await c.config.plan(manifest={"kind": "Agent"})
    assert rec.requests[1].method == "POST"
