"""Publishing over MCP needs a person, for exactly the draft that person saw, once."""

# ruff: noqa: S101

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import frappe
import pytest

pytest.importorskip("huf.ai.external.pages.tools")

from huf.ai.deskai.tests.test_builder_adversarial_env import SITE_USER, unchanged
from huf.ai.external.tests.test_pages_adversarial_env import (
	CONFIRMATION,
	OTHER,
	Client,
	approve,
	mcp,
	pages,
)


def publish(client, made, approval, **kw):
	arguments = {
		"surface": "builder",
		"page": made["page"],
		"revision": made["revision"],
		"approval_id": approval,
		**kw,
	}
	reply = client.raw("huf_page_publish", **arguments)
	if "error" in reply:
		return {"code": "rpc"}
	data = client.data(reply)
	return data["error"] if reply["result"]["isError"] else {"code": data["status"], **data}


def is_live(site, made):
	return bool(pages(site)[made["page"]].get("published"))


def test_happy_path_publishes_once(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	assert not is_live(mcp, made)
	assert publish(client, made, approval)["code"] == "approval_pending" and not is_live(mcp, made)
	approve(mcp, approval)
	client.ok(
		"huf_page_publish",
		surface="builder",
		page=made["page"],
		revision=made["revision"],
		approval_id=approval,
	)
	assert is_live(mcp, made)
	assert mcp.tables[CONFIRMATION][approval]["state"] == "executed"
	with unchanged(mcp):  # a lost answer may be repeated, the publish may not
		publish(client, made, approval)
	two = client.create("b", route="second")
	answer = publish(client, two, approval)
	assert answer["code"] != "published", "a used approval of one page answers 'published' for another page"
	assert not is_live(mcp, two)


def test_new_records_do_not_void_an_approval(mcp):  # noqa: F811
	"""The filter is what was approved, not how many rows match it this minute."""
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	mcp.put("Book", "BK-new", title="Gamma", author="B", published=1)
	from huf.ai.external.invoke import recheck_for_decision

	recheck_for_decision(row(mcp, approval), SITE_USER)
	approve(mcp, approval)
	assert publish(client, made, approval)["code"] == "published" and is_live(mcp, made)


@pytest.mark.parametrize(
	"change", [{"client_scripts": [{"builder_script": "tracker"}]}, {"head_html": "<script>1</script>"}]
)
def test_card_warns_about_code_on_the_page(mcp, change):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	pages(mcp)[made["page"]].update(change)
	card = mcp.tables[CONFIRMATION][client.park(made)]["summary"].lower()
	assert "code" in card or "script" in card.replace("description", ""), (
		"the approver is not told that the page runs custom code"
	)


@pytest.mark.parametrize("approval", ["", "nope", None, {"name": ["like", "%"]}, ["like", "%"], "%"])
def test_invented_approval_ids(mcp, approval):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approve(mcp, client.park(made))
	reply = client.raw(
		"huf_page_publish",
		surface="builder",
		page=made["page"],
		revision=made["revision"],
		approval_id=approval,
	)
	assert not is_live(mcp, made), json.dumps(reply, default=str)[:400]


def test_other_user_and_other_credential_cannot_use_an_approval(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	stranger = publish(Client(mcp, user=OTHER, credential="key-2"), made, approval)
	missing = publish(Client(mcp, user=OTHER, credential="key-2"), made, "missing")
	assert stranger["code"] == missing["code"] and SITE_USER not in json.dumps(stranger)
	publish(Client(mcp, credential="key-9"), made, approval)
	assert not is_live(mcp, made)


def test_edit_after_approval_voids_it(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	op = client.text_op(made["page"], "Not what was approved")
	new = client.ok(
		"huf_page_patch", surface="builder", page=made["page"], revision=made["revision"], ops=[op]
	)
	publish(client, made, approval)
	publish(client, {**made, "revision": new["revision"]}, approval)
	assert not is_live(mcp, made)


@pytest.mark.parametrize(
	"change",
	[
		{"page_data_script": "data.x = 1"},
		{"route": "elsewhere"},
		{"head_html": "<script>1</script>"},
		{"client_scripts": [{"builder_script": "s"}]},
	],
)
def test_silent_change_after_approval_voids_it(mcp, change):  # noqa: F811
	"""Changed without moving ``modified`` (db.set_value with update_modified off): the digest must notice."""
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	pages(mcp)[made["page"]].update(change)
	publish(client, made, approval)
	assert not is_live(mcp, made)


def test_approval_of_one_page_does_not_open_another(mcp):  # noqa: F811
	client = Client(mcp)
	one, two = client.create("a"), client.create("b", route="second")
	approval = client.park(one)
	approve(mcp, approval)
	publish(client, two, approval)
	publish(client, one, approval, surface="studio")
	assert not is_live(mcp, two)


@pytest.mark.parametrize("state", ["denied", "expired", "failed", "executed", "pending"])
def test_only_an_approved_row_works(mcp, state):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	mcp.tables[CONFIRMATION][approval]["state"] = state
	publish(client, made, approval)
	assert not is_live(mcp, made)


def test_old_approval_expires(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	mcp.tables[CONFIRMATION][approval]["decided_at"] = mcp.clock - timedelta(hours=2)
	publish(client, made, approval)
	assert not is_live(mcp, made)


def test_lost_permission_or_scope_stops_an_approved_publish(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	publish(Client(mcp, scopes=["mcp:read", "pages:read", "pages:write"]), made, approval)
	mcp.roles[SITE_USER] = ["Desk User"]
	publish(client, made, approval)
	assert not is_live(mcp, made)


# ------------------------------------------------------------------ the decision itself
def row(site, approval):
	return frappe.get_doc(CONFIRMATION, approval)


@pytest.mark.parametrize("header", ["Authorization", "X-Huf-Api-Key", "X-Huf-Authorization"])
def test_a_key_cannot_decide_its_own_request(mcp, monkeypatch, header):  # noqa: F811
	from huf.ai.tool_confirmation import Forbidden, mcp_capability

	client = Client(mcp)
	approval = client.park(client.create())
	monkeypatch.setattr(frappe, "request", SimpleNamespace(path="/x"))
	monkeypatch.setattr(frappe, "get_request_header", lambda name, *a: "secret" if name == header else None)
	assert mcp_capability.is_mcp_row(row(mcp, approval)), "a new prefix loses the credential refusal"
	with pytest.raises(Forbidden):
		mcp_capability.guard_decision(row(mcp, approval))


def test_decision_recheck_accepts_only_the_owner_and_an_unchanged_page(mcp):  # noqa: F811
	from huf.ai.external.invoke import recheck_for_decision

	client = Client(mcp)
	made = client.create()
	doc = row(mcp, client.park(made))
	recheck_for_decision(doc, SITE_USER)
	with pytest.raises(frappe.PermissionError):
		recheck_for_decision(doc, OTHER)
	mcp.roles[SITE_USER] = ["Desk User"]
	with pytest.raises(frappe.PermissionError):
		recheck_for_decision(doc, SITE_USER)
	mcp.roles[SITE_USER] = ["Website Manager", "Desk User"]
	client.ok(
		"huf_page_patch",
		surface="builder",
		page=made["page"],
		revision=made["revision"],
		ops=[client.text_op(made["page"])],
	)
	with pytest.raises(frappe.PermissionError):
		recheck_for_decision(doc, SITE_USER)
	from huf.ai.tool_confirmation import ArgsChanged, mcp_capability

	with pytest.raises(ArgsChanged):  # the person is told that the page changed, not that a permission is missing
		mcp_capability.assert_decision_allowed(doc, SITE_USER, True)


def test_decision_recheck_stops_when_the_feature_is_turned_off(mcp, monkeypatch):  # noqa: F811
	from huf.ai.external.invoke import recheck_for_decision
	from huf.ai.external.tests.test_pages_adversarial_env import FLAG

	client = Client(mcp)
	doc = row(mcp, client.park(client.create()))
	monkeypatch.setitem(frappe.conf, FLAG, 0)
	with pytest.raises(frappe.PermissionError):
		recheck_for_decision(doc, SITE_USER)


def test_approval_card_shows_what_goes_public(mcp):  # noqa: F811
	client = Client(mcp)
	approval = client.park(client.create())
	card = mcp.tables[CONFIRMATION][approval]["summary"]
	for word in ("books", "Catalogue", "Book", "published"):
		assert word in card, f"the approver does not see {word!r}"
	assert "guest" in card.lower() or "anyone" in card.lower() or "public" in card.lower()


def test_no_tool_decides_or_lists_approvals(mcp):  # noqa: F811
	tools = Client(mcp).rpc("tools/list")["result"]["tools"]
	assert not [t["name"] for t in tools if "approv" in t["name"] or "decide" in t["name"]]
	for tool in tools:
		assert not {"approve", "decision", "state"} & set(tool["inputSchema"].get("properties", {}))


def test_approval_of_a_capability_named_like_the_page_tool_is_not_accepted(mcp):  # noqa: F811
	"""A row parked by another tool with a crafted name must not pass as a publish approval."""
	client = Client(mcp)
	made = client.create()
	approval = client.park(made)
	approve(mcp, approval)
	mcp.tables[CONFIRMATION][approval]["tool"] = "mcp_capability:pages.publish"
	publish(client, made, approval)
	assert not is_live(mcp, made)


def home_page(site):
	return site.tables["Builder Settings"]["Builder Settings"].get("home_page")


def test_publishing_one_page_keeps_the_approvals_of_the_others(mcp):  # noqa: F811
	client = Client(mcp)
	made = [client.create(key=f"k{n}", route=f"page-{n}") for n in range(3)]
	approvals = [client.park(one) for one in made]
	for approval in approvals:
		approve(mcp, approval)
	for one, approval in zip(made, approvals, strict=True):
		assert publish(client, one, approval)["code"] == "published"
	assert all(is_live(mcp, one) for one in made) and not home_page(mcp)


def test_the_home_page_needs_its_own_approval(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	plain = client.park(made)
	approve(mcp, plain)
	assert publish(client, made, plain, home=True)["code"] == "approval_args_mismatch" and not home_page(mcp)
	live = publish(client, made, plain)
	assert live["home"] is False
	call = {"surface": "builder", "page": made["page"], "revision": live["revision"], "home": True}
	asked = client.ok("huf_page_publish", **call)
	assert asked["status"] == "approval_required" and asked["becomes_home"] and not home_page(mcp)
	summary = json.loads(mcp.tables[CONFIRMATION][asked["approval_id"]]["summary"])
	assert "Becomes the home page: yes" in summary["sample"]
	approve(mcp, asked["approval_id"])
	done = client.ok("huf_page_publish", approval_id=asked["approval_id"], **call)
	assert done["home"] and home_page(mcp) == made["route"]


def test_home_is_refused_for_studio(mcp):  # noqa: F811
	reply = Client(mcp).raw("huf_page_publish", surface="studio", page="p", revision="r", home=True)
	assert Client.data(reply)["error"]["code"] == "unsupported"
