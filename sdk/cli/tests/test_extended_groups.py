import json

from helpers import err, ok


def body(r, i=0):
    return json.loads(r.requests[i].content)


def test_catalogue_list_and_get_for_every_group(cli):
    for group, path in [
        ("tools", "tools"),
        ("skills", "skills"),
        ("mcp", "mcp-servers"),
        ("flows", "flows"),
        ("procedures", "procedures"),
        ("providers", "providers"),
        ("gateways", "gateways"),
    ]:
        r = cli([group, "list", "--limit", "5", "--q", "x"], ok({"items": [{"id": "i1", "name": "N"}]}))
        assert r.exit_code == 0 and r.json()["items"][0]["id"] == "i1"
        assert r.requests[0].url.path == f"/huf/api/v1/{path}"
        assert r.requests[0].url.params["limit"] == "5" and r.requests[0].url.params["q"] == "x"
        g = cli([group, "get", "i1"], ok({"id": "i1", "name": "N"}))
        assert g.exit_code == 0 and g.requests[0].url.path.endswith(f"/{path}/i1")


def test_catalogue_filters_and_bad_filter(cli):
    r = cli(["tools", "list", "-F", "tool-type=http"], ok({"items": []}))
    assert r.requests[0].url.params["tool_type"] == "http"
    bad = cli(["tools", "list", "-F", "nope=1"], ok({"items": []}))
    assert bad.exit_code == 2 and not bad.requests


def test_catalogue_id_cannot_alter_route_and_not_found(cli):
    r = cli(["flows", "get", "a/../x"], ok({"id": "x"}))
    assert "/flows/a%2F..%2Fx" in str(r.requests[0].url)
    assert cli(["flows", "get", "zz"], err(404, "not_found")).exit_code == 4


def test_knowledge_flow(cli):
    assert cli(["knowledge", "sources"], ok({"items": [{"id": "s1"}]})).json()["items"][0]["id"] == "s1"
    c = cli(["knowledge", "create", "Docs", "--type", "Vector"], ok({"id": "s1"}, 201))
    assert body(c)["source_name"] == "Docs" and body(c)["knowledge_type"] == "Vector"
    i = cli(
        ["knowledge", "import", "s1", "--kind", "url", "--config", '{"url": "http://a"}'],
        ok({"id": "i1"}, 202),
    )
    assert i.requests[0].url.path.endswith("/knowledge/sources/s1/imports")
    assert body(i) == {"source_kind": "url", "config": {"url": "http://a"}}
    s = cli(["knowledge", "status", "i1", "--items"], ok({"id": "i1", "status": "running"}))
    assert s.requests[0].url.params["include_items"] == "true"
    assert (
        cli(["knowledge", "cancel", "i1"], ok({"id": "i1", "status": "cancelled"})).requests[0].method
        == "POST"
    )
    q = cli(["knowledge", "search", "s1", "hello", "--top-k", "3"], ok({"results": []}))
    assert body(q) == {"query": "hello", "top_k": 3}


def test_knowledge_import_config_validation(cli, tmp_path):
    assert cli(["knowledge", "import", "s1", "--kind", "url", "--config", "[1]"]).exit_code == 2
    assert cli(["knowledge", "import", "s1", "--kind", "url", "--config", "nope"]).exit_code == 2
    f = tmp_path / "c.json"
    f.write_text('{"a": 1}')
    r = cli(["knowledge", "import", "s1", "--kind", "file", "--config", f"@{f}"], ok({"id": "i"}))
    assert body(r)["config"] == {"a": 1}
    assert cli(["knowledge", "import", "s1", "--kind", "x", "--config", "@/missing.json"]).exit_code == 2


PLAN = {
    "ok": True,
    "dry_run": True,
    "summary": {"create": 1},
    "items": [{"kind": "agent", "name": "A", "action": "create"}],
}


def test_apply_and_diff(cli, tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("kind: agent\nname: A\n")
    d = cli(["diff", "-f", str(f)], ok(PLAN))
    assert d.requests[0].url.path.endswith("/config/plan") and body(d) == {"yaml": "kind: agent\nname: A\n"}
    dr = cli(["apply", "-f", str(f), "--dry-run"], ok(PLAN))
    assert dr.requests[0].url.path.endswith("/config/plan")
    a = cli(["apply", "-f", str(f), "--atomic"], ok({**PLAN, "applied": True}))
    assert a.exit_code == 0 and a.requests[0].url.path.endswith("/config/apply") and body(a)["atomic"] is True
    assert a.requests[0].headers.get("idempotency-key")


def test_apply_idempotent_noop_replay(cli, tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("kind: agent\nname: A\n")
    noop = {
        "ok": True,
        "summary": {"noop": 1},
        "items": [{"kind": "agent", "name": "A", "action": "noop", "status": "unchanged"}],
    }
    r = cli(["apply", "-f", str(f)], ok(noop), ok(noop))
    again = cli(["apply", "-f", str(f)], ok(noop))
    assert r.json() == again.json() and "unchanged" in r.stdout


def test_apply_errors(cli, tmp_path, monkeypatch):
    f = tmp_path / "m.yaml"
    f.write_text("x: 1")
    bad = cli(["apply", "-f", str(f)], ok({"ok": False, "summary": {"error": 1}, "items": []}))
    assert bad.exit_code == 5
    assert cli(["apply", "-f", str(tmp_path / "none.yaml")]).exit_code == 2
    e = tmp_path / "e.yaml"
    e.write_text("  \n")
    assert cli(["apply", "-f", str(e)]).exit_code == 2
    assert cli(["apply", "-f", str(f)], err(403, "permission_denied")).exit_code == 3
    for k in ("HUF_SITE", "HUF_API_KEY"):
        monkeypatch.delenv(k)
    assert cli(["apply", "-f", str(f)], authed=False).exit_code == 3


def test_apply_stdin(cli):
    r = cli(["apply", "-f", "-"], ok(PLAN), input="kind: agent\n")
    assert body(r)["yaml"] == "kind: agent\n"


def test_approvals(cli):
    r = cli(
        ["approvals", "list", "--source", "agent"],
        ok({"items": [{"id": "ap1", "source": "agent", "status": "pending"}]}),
    )
    assert r.requests[0].url.params["source"] == "agent"
    a = cli(["approvals", "approve", "ap1", "--comment", "ok"], ok({"id": "ap1", "decision": "approve"}))
    assert a.requests[0].url.path.endswith("/approvals/ap1/decision")
    assert body(a) == {"decision": "approve", "comment": "ok"}
    d = cli(["approvals", "deny", "ap1"], ok({"id": "ap1", "decision": "deny"}))
    assert body(d) == {"decision": "deny"}
    assert cli(["approvals", "approve", "ap1"], err(403, "permission_denied")).exit_code == 3
    assert cli(["approvals", "deny", "ap1"], err(409, "conflict")).exit_code == 6


def test_monitoring(cli):
    h = cli(["monitoring", "health", "--window-hours", "6"], ok({"status": "ok"}))
    assert h.requests[0].url.params["window_hours"] == "6"
    f = cli(["monitoring", "failures", "--agent", "a1"], ok({"items": [{"id": "r1"}]}))
    assert f.requests[0].url.params["agent_id"] == "a1"


def test_global_dry_run_does_not_send_mutations(cli):
    r = cli(["--dry-run", "approvals", "approve", "ap1"])
    assert r.exit_code == 0 and r.json()["dry_run"] is True and not r.requests
