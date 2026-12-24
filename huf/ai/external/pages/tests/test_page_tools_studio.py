# ruff: noqa: S101
"""The page tools on Studio, through the real dispatcher and authoring engine on an in-memory site."""

import copy
import json

import pytest

from huf.ai.external.pages.tests.fake_site import ADMIN, STAFF

PAGE = {
	"app": "new:Service desk",
	"archetype": "work_queue",
	"title": "Open requests",
	"doctype": "Service Request",
	"fields": ["subject", "customer", "status", "due_date"],
	"primary_action": {"kind": "create_doc", "fields": ["subject", "customer"], "label": "New request"},
}


def make(client, spec=PAGE, key="k1", **kwargs):
	return client.call("create", surface="studio", spec=spec, idempotency_key=key, **kwargs)


def text_block(client, page):
	"""The id of the first text on the page, as an agent finds it in the outline."""
	outline = client.call("read", surface="studio", page=page)["outline"]
	return next(line.split()[0] for line in outline.splitlines() if " TextBlock text=" in line)


# --------------------------------------------------------------------- flags and listing
def test_page_tools_are_listed_only_with_their_own_flag(client):
	names = lambda: [t["name"] for t in client.rpc("tools/list")["result"]["tools"]]  # noqa: E731
	assert names() == [f"huf_page_{n}" for n in ("guide", "inspect", "validate", "create", "read", "patch", "check", "publish")]
	client.site.conf["huf_mcp_published_capabilities"] = 1
	assert names()[-2:] == ["huf_discover", "huf_invoke"]
	client.site.conf["huf_mcp_page_authoring"] = 0
	assert names() == ["huf_discover", "huf_invoke"]


def test_a_tool_of_a_group_that_is_off_is_unknown(client):
	assert client.rpc("tools/call", name="huf_invoke", arguments={"capability": "x"})["error"]["code"] == -32602
	client.site.conf.update(huf_mcp_page_authoring=0, huf_mcp_published_capabilities=1)
	assert client.rpc("tools/call", name="huf_page_guide", arguments={"surface": "studio"})["error"]["code"] == -32602


def test_initialize_points_to_the_guide_only_when_on(client):
	assert "huf_page_guide" in client.rpc("initialize")["result"]["instructions"]
	client.site.conf["huf_mcp_page_authoring"] = 0
	assert "instructions" not in client.rpc("initialize")["result"]


def test_no_tool_decides_deletes_or_unpublishes(client):
	for name in client.tools.TOOLS:
		assert not any(word in name for word in ("approv", "decide", "delete", "unpublish", "script"))


# --------------------------------------------------------------------- scopes and roles
def test_missing_scope_is_refused(client):
	reader = client.context(scopes=("mcp:read", "pages:read"))
	assert client.refused("create", reader, surface="studio", spec=PAGE, idempotency_key="k")["code"] == "scope_missing"
	assert client.refused("guide", client.context(scopes=("mcp:read",)), surface="studio")["code"] == "scope_missing"
	made = make(client)
	writer = client.context(scopes=("mcp:read", "pages:read", "pages:write"))
	error = client.refused("publish", writer, surface="studio", page=made["page"], revision=made["revision"])
	assert error["code"] == "scope_missing"
	assert client.site.events[-1]["event"] == "deny"


def test_unrestricted_oauth_token_may_read_but_not_write_or_publish(client):
	made = make(client)
	token = lambda: client.context(scopes=None, mode="oauth", credential=None)  # noqa: E731
	assert client.call("read", token(), surface="studio", page=made["page"])["page"] == made["page"]
	assert client.refused("create", token(), surface="studio", spec=PAGE, idempotency_key="z")["code"] == "scope_missing"
	where = {"surface": "studio", "page": made["page"], "revision": made["revision"]}
	assert client.refused("patch", token(), ops=[{"op": "remove", "block": "x"}], **where)["code"] == "scope_missing"
	assert client.refused("publish", token(), **where)["code"] == "scope_missing"


def test_new_app_needs_system_manager_and_studio_permission(client):
	error = client.refused("create", client.context(STAFF), surface="studio", spec=PAGE, idempotency_key="k")
	assert (error["code"], "System Manager" in error["message"]) == ("permission_denied", True)
	client.site.denied.add((ADMIN, "Studio Page", "create"))
	assert client.refused("create", surface="studio", spec=PAGE, idempotency_key="k")["code"] == "permission_denied"
	assert not client.site.db.rows("Studio App")


def test_page_the_user_cannot_read_looks_missing(client):
	made = make(client)
	client.site.denied.add((STAFF, "Studio Page", "read"))
	hidden = client.refused("read", client.context(STAFF), surface="studio", page=made["page"])
	unknown = client.refused("read", client.context(STAFF), surface="studio", page="nope")
	assert hidden["code"] == unknown["code"] == "not_found"


# --------------------------------------------------------------------- create
def test_create_saves_an_unpublished_draft_with_no_model_agent_or_flow(client):
	made = make(client)
	rows = client.site.db.rows
	page = rows("Studio Page")[made["page"]]
	assert (page["blocks"], page.get("published"), page["allow_guest"]) == ([], None, 0)
	assert made["published"] is False and made["route"] == "/service-desk"
	assert made["preview_url"] == "https://site.test/dev/service-desk"
	for doctype in ("AI Provider", "AI Model", "Agent", "Flow Definition", "Agent Run", "Agent Conversation"):
		assert not rows(doctype)
	assert "layout" not in json.dumps(made), "the spec or plan is not echoed"
	event = next(e for e in client.site.events if e["event"] == "page_create")
	assert (event["page"], event["digest"]) == (made["page"], made["digest"])


def test_several_pages_share_one_app_and_keep_their_bindings_apart(client):
	common = {k: v for k, v in PAGE.items() if k != "app"}
	board = {**common, "archetype": "board", "route": "/board", "title": "Request board", "group_by": "status"}
	made = make(client, {"app": "new:Service desk", "pages": [common, board]})
	assert [p["route"] for p in made["pages"]] == ["/service-desk", "/service-desk/board"]
	first, second = (client.site.db.rows("Studio Page")[p["page"]] for p in made["pages"])
	names = [{r["resource_name"] for r in page["resources"]} for page in (first, second)]
	assert "items" in names[0] and "items_2" in names[1] and "items" not in names[1]
	assert "/board" in json.dumps(first["draft_blocks"]), "the first page's sidebar already links the second"


def test_every_error_of_every_page_comes_back_at_once(client):
	common = {k: v for k, v in PAGE.items() if k != "app"}
	bad = {**common, "fields": ["subject", "deadline"], "filters": [["status", "=", "Opn"]], "title": "B", "route": "/b"}
	spec = {"app": "new:Desk", "pages": [{**common, "archetype": "listy"}, bad]}
	error = client.refused("create", surface="studio", spec=spec, idempotency_key="k")
	found = {e["path"]: e for e in error["errors"]}
	assert set(found) == {"pages[0].archetype", "pages[1].fields[1]", "pages[1].filters[0]"}
	field = found["pages[1].fields[1]"]
	assert field["code"] == "unknown_field"
	assert "due_date" in field["allowed"] and "(" not in "".join(field["allowed"])
	assert found["pages[1].filters[0]"]["allowed"] == ["Open", "Waiting", "Closed"]
	assert client.call("validate", surface="studio", spec=spec)["errors"] == error["errors"]


def test_validate_writes_nothing_and_agrees_with_create(client):
	result = client.call("validate", surface="studio", spec={"params": PAGE})
	assert result["ok"] and result["mode"] == "create_app"
	assert result["exposure"]["guest_visible"] is False
	assert not client.site.db.rows("Studio App")
	make(client)


def test_failure_halfway_leaves_nothing_behind(client):
	common = {k: v for k, v in PAGE.items() if k != "app"}
	spec = {"app": "new:Service desk", "pages": [common, {**common, "title": "Second", "route": "/second"}]}
	client.site.fail_on, client.site.fail_title = "Studio Page", "Second"
	error = client.refused("create", surface="studio", spec=spec, idempotency_key="k")
	assert error == {"code": "execution_failed", "message": "The call failed on the server. Nothing was saved."}
	for doctype in ("Studio App", "Studio Page", "Huf Studio Action Spec", "Studio Component"):
		assert not client.site.db.committed.get(doctype), doctype
	client.site.fail_on = None
	assert make(client, spec, key="k")["page"], "the key is free again after a failure"


def test_replayed_create_returns_the_first_page(client):
	first = make(client)
	again = make(client)
	assert again["idempotent_replay"] and again["page"] == first["page"]
	assert len(client.site.db.rows("Studio Page")) == 1
	other = {**PAGE, "title": "Other"}
	assert client.refused("create", surface="studio", spec=other, idempotency_key="k1")["code"] == "idempotency_conflict"
	client.site.db.tables = {}
	client.site.db.commit()
	assert "idempotent_replay" not in make(client), "a page that is gone is created again"


def test_existing_app_gets_pages_and_new_with_its_name_is_explained(client):
	make(client)
	error = client.refused("create", surface="studio", spec={**PAGE, "title": "X"}, idempotency_key="k2")
	assert error["errors"][0]["fix"].startswith("Use app 'service-desk'")
	added = make(client, {**PAGE, "app": "service-desk", "title": "Late", "route": "/late"}, key="k3")
	assert added["route"] == "/service-desk/late"


def test_app_of_another_user_is_refused_even_when_huf_built_it(client):
	make(client)
	spec = {**PAGE, "app": "service-desk", "title": "Late", "route": "/late"}
	error = client.refused("create", client.context(STAFF), surface="studio", spec=spec, idempotency_key="k9")
	assert (error["code"], "another user" in error["message"]) == ("permission_denied", True)
	assert len(client.site.db.rows("Studio Page")) == 1


def test_replay_needs_read_access_still(client):
	made = make(client)
	client.site.denied.add((ADMIN, "Studio Page", "read"))
	error = client.refused("create", surface="studio", spec=PAGE, idempotency_key="k1")
	assert error["code"] == "permission_denied" and made["page"] not in str(error)


def test_create_and_patch_answers_include_the_check(client):
	made = make(client)
	assert made["sources"][0]["ok"] is True and "findings" in made
	ops = [{"op": "set_text", "block": text_block(client, made["page"]), "text": "Requests"}]
	args = {"surface": "studio", "page": made["page"], "ops": ops}
	saved = client.call("patch", revision=made["revision"], **args)
	assert saved["sources"]
	assert "sources" not in client.call("patch", revision=saved["revision"], check=False, **args)


def test_a_failing_check_does_not_fail_the_create(client, monkeypatch):
	def broken(page):
		raise RuntimeError("secret")

	monkeypatch.setattr(client.studio, "check", broken)
	made = make(client)
	assert made["check_error"]["code"] == "execution_failed" and "secret" not in str(made)
	assert client.site.db.committed["Studio Page"]


def test_hourly_create_limit(client, monkeypatch):
	from importlib import import_module

	monkeypatch.setattr(import_module("huf.ai.external.pages.gate"), "CREATES_PER_HOUR", 0)
	assert client.refused("create", surface="studio", spec=PAGE, idempotency_key="k")["code"] == "rate_limited"


# --------------------------------------------------------------------- read, patch, check
def test_patch_needs_the_latest_revision(client):
	made = make(client)
	block = text_block(client, made["page"])
	args = {"surface": "studio", "page": made["page"], "ops": [{"op": "set_text", "block": block, "text": "Requests"}]}
	dry = client.call("patch", revision=made["revision"], dry_run=True, **args)
	assert dry["revision"] == made["revision"] and dry["diff"][0]["after"] == "Requests"
	saved = client.call("patch", revision=made["revision"], **args)
	assert saved["revision"] != made["revision"] and saved["digest"] != made["digest"]
	stale = client.refused("patch", revision=made["revision"], **args)
	assert (stale["code"], "huf_page_read" in stale["fix"]) == ("stale_revision", True)


def test_patch_reports_every_bad_op_and_saves_none(client):
	made = make(client)
	block = text_block(client, made["page"])
	before = copy.deepcopy(client.site.db.rows("Studio Page")[made["page"]])
	ops = [
		{"op": "set_text", "block": block, "text": "Fine"},
		{"op": "set_style", "block": block, "style": {"color": "#ff0000"}},
		{"op": "set_text", "block": "nope", "text": "x"},
		{"op": "set_text", "block": block, "text": "<script>1</script>"},
	]
	error = client.refused("patch", surface="studio", page=made["page"], revision=made["revision"], ops=ops)
	assert [e["path"] for e in error["errors"]] == ["ops[1]", "ops[2]", "ops[3]"]
	assert client.site.db.rows("Studio Page")[made["page"]] == before


def test_filter_change_is_refused_once_published(client):
	made = make(client)
	ops = [{"op": "set_filter", "resource": "items", "field": "status", "operator": "=", "value": "Open"}]
	args = {"surface": "studio", "page": made["page"], "ops": ops}
	saved = client.call("patch", revision=made["revision"], **args)
	client.site.db.rows("Studio Page")[made["page"]]["published"] = 1
	error = client.refused("patch", revision=saved["revision"], **args)
	assert (error["code"], error["errors"][0]["path"]) == ("unsupported", "ops[0]")


def test_file_backed_page_is_refused(client):
	made = make(client)
	client.site.db.rows("Studio Page")[made["page"]]["is_standard"] = 1
	ops = [{"op": "remove", "block": "x"}]
	assert client.refused("patch", surface="studio", page=made["page"], revision=made["revision"], ops=ops)["code"] == "unsupported"


def test_check_runs_the_sources_as_the_caller(client):
	made = make(client)
	assert client.call("check", surface="studio", page="service-desk/")["page"] == made["page"]
	assert client.call("check", surface="studio", page=made["page"])["sources"][0] == {
		"name": "items", "doctype": "Service Request", "ok": True, "rows": 0,
	}  # fmt: skip
	client.site.denied.add((ADMIN, "Service Request", "read"))
	assert client.call("check", surface="studio", page=made["page"])["sources"][0]["ok"] is False


def test_inspect_gives_fields_in_one_line_each(client):
	made = make(client)
	listed = client.call("inspect", surface="studio", query="service")
	assert listed["doctypes"] == ["Service Request"] and listed["apps"][0]["pages"][0]["page"] == made["page"]
	(found,) = client.call("inspect", surface="studio", doctypes=["Service Request"])["doctypes"]
	assert found["fields"]["status"] == "Select [Open|Waiting|Closed]"
	assert found["fields"]["customer"] == "Link -> Customer required"
	mixed = client.call("inspect", surface="studio", doctypes=["Service Requests", "Service Request"])
	assert mixed["apps"][0]["pages"] and mixed["doctypes"][1]["fields"]
	assert mixed["doctypes"][0]["error"]["allowed"] == ["Service Request"]
	client.site.denied.add((ADMIN, "Customer", "read"))
	(refused,) = client.call("inspect", surface="studio", doctypes=["Customer"])["doctypes"]
	assert refused["error"]["code"] == "not_permitted" and "role" in refused["error"]["fix"]


# --------------------------------------------------------------------- arguments
def test_arguments_are_checked_together_and_json_text_is_accepted(client):
	error = client.refused("create", surface="web", extra=1)
	assert error["code"] == "invalid_arguments" and len(error["errors"]) == 4
	assert client.call("validate", surface="studio", spec=json.dumps(PAGE))["ok"]
	assert client.refused("validate", surface="studio", spec="{")["code"] == "invalid_arguments"
	big = {**PAGE, "title": "x" * 70_000}
	assert client.refused("validate", surface="studio", spec=big)["code"] == "arguments_too_large"


@pytest.mark.parametrize("name", ["validate", "create"])
def test_guest_pages_are_not_made_on_studio(client, name):
	plan = {
		"version": 2, "app": {"title": "Desk", "slug": "desk"}, "bindings": [], "actions": [],
		"pages": [{"id": "home", "title": "Home", "route": "/", "guest_access": True, "layout": [{"kind": "heading", "text": "Hi"}]}],
	}  # fmt: skip
	result = client.raw(name, surface="studio", spec=plan, **({"idempotency_key": "k"} if name == "create" else {}))
	assert "signed-in users" in result["content"][0]["text"]
