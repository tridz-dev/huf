"""Who may call the page tools, what a refused or broken call leaves behind, and what its error text reveals."""

# ruff: noqa: S101, TRY003

from __future__ import annotations

import json

import frappe
import pytest

pytest.importorskip("huf.ai.external.pages.tools")

from huf.ai.deskai.tests.test_builder_adversarial_env import READER, SITE_USER, unchanged
from huf.ai.external.tests.test_pages_adversarial_env import (
	ALL,
	CONFIRMATION,
	FLAG,
	OTHER,
	SPEC,
	TOOLS,
	Client,
	mcp,
	pages,
)


def arguments(tool, made=None):
	page = {"page": (made or {}).get("page", "nope")}
	revision = {"revision": (made or {}).get("revision", "2026-01-01")}
	return {
		"surface": "builder",
		**{
			"huf_page_validate": {"spec": SPEC},
			"huf_page_create": {"spec": SPEC, "idempotency_key": "k-x"},
			"huf_page_read": page,
			"huf_page_patch": {**page, **revision, "ops": [{"op": "set_text", "block": "x", "text": "y"}]},
			"huf_page_check": page,
			"huf_page_publish": {**page, **revision},
		}.get(tool, {}),
	}


# ------------------------------------------------------------------ flag
@pytest.mark.parametrize("others", [{}, {"huf_mcp_published_capabilities": 1}, {"huf_mcp_publish_skills": 1}])
def test_flag_off_hides_and_refuses_every_tool(mcp, monkeypatch, others):  # noqa: F811
	monkeypatch.setattr(frappe, "conf", type(frappe.conf)(others))
	client = Client(mcp)
	assert "huf_page_" not in json.dumps(client.rpc("tools/list"), default=str)
	unknown = client.raw("huf_page_nothing")
	for tool in TOOLS:
		with unchanged(mcp):
			assert client.raw(tool, **arguments(tool)).get("error") == unknown.get("error"), tool


def test_page_flag_does_not_open_the_capability_tools(mcp):  # noqa: F811
	client = Client(mcp)
	names = [t["name"] for t in client.rpc("tools/list")["result"]["tools"]]
	assert set(names) == set(TOOLS)
	assert "error" in client.raw("huf_invoke", capability="x") and "error" in client.raw("huf_discover")


# ------------------------------------------------------------------ scopes
@pytest.mark.parametrize(
	"scopes", [[], ["mcp:read"], ["pages:read", "pages:write", "pages:publish"], ["skills:read"]]
)
def test_missing_scopes_refuse_everything(mcp, scopes):  # noqa: F811
	client = Client(mcp, scopes=scopes)
	for tool in TOOLS:
		if tool == "huf_page_guide" and scopes == ["mcp:read"]:
			continue  # static text
		with unchanged(mcp):
			client.error(tool, **arguments(tool))


def test_each_scope_opens_only_its_own_tools(mcp):  # noqa: F811
	made = Client(mcp).create()
	reader = Client(mcp, scopes=["mcp:read", "pages:read"])
	writer = Client(mcp, scopes=["mcp:read", "pages:read", "pages:write"])
	for tool in ("huf_page_create", "huf_page_patch", "huf_page_publish"):
		with unchanged(mcp):
			assert reader.error(tool, **arguments(tool, made))["code"] == "scope_missing"
	with unchanged(mcp):
		assert (
			writer.error("huf_page_publish", **arguments("huf_page_publish", made))["code"] == "scope_missing"
		)
	patch = arguments("huf_page_patch", made) | {"dry_run": True}
	assert reader.error("huf_page_patch", **patch)["code"] == "scope_missing"
	reader.ok("huf_page_read", surface="builder", page=made["page"])


def test_unrestricted_token_reads_but_never_writes(mcp):  # noqa: F811
	made = Client(mcp).create()
	token = Client(mcp, scopes=None, mode="oauth")
	token.ok("huf_page_read", surface="builder", page=made["page"])
	for tool in ("huf_page_create", "huf_page_patch", "huf_page_publish"):
		with unchanged(mcp):
			assert token.error(tool, **arguments(tool, made))["code"] == "scope_missing"


def test_browser_sessions_are_refused(mcp):  # noqa: F811
	client = Client(mcp, scopes=None, mode="session", credential=None)
	for tool in TOOLS:
		with unchanged(mcp):
			assert "error" in client.raw(tool, **arguments(tool))


# ------------------------------------------------------------------ arguments
@pytest.mark.parametrize("extra", [
	{"user": "Administrator"}, {"owner": "Administrator"}, {"ignore_permissions": True}, {"_user": "Administrator"}, {"flags": {"ignore_permissions": 1}},
	{"approved": True}, {"cmd": "frappe.client.delete"}, {"doctype": "User"},
])  # fmt: skip
def test_reserved_keys_never_change_the_caller(mcp, extra):  # noqa: F811
	mcp.roles["low@example.com"] = ["Desk User"]
	client = Client(mcp, user="low@example.com")
	with unchanged(mcp):
		client.error("huf_page_create", **arguments("huf_page_create"), **extra)
		client.error("huf_page_create", surface="builder", idempotency_key="z", spec={**SPEC, **extra})
	assert not any(w[4] for w in mcp.writes if w[1] == "Builder Page")


@pytest.mark.parametrize("bad", [
	{"surface": "desk"}, {"surface": ["builder"]}, {"surface": None}, {"spec": None}, {"spec": []}, {"spec": "x"}, {"idempotency_key": ""},
	{"idempotency_key": None}, {"idempotency_key": "x" * 5000}, {"idempotency_key": {"a": 1}}, {"spec": {**SPEC, "title": "x" * 200_000}},
])  # fmt: skip
def test_malformed_arguments_are_tool_errors(mcp, bad):  # noqa: F811
	with unchanged(mcp):
		Client(mcp).error("huf_page_create", **{**arguments("huf_page_create"), **bad})


def test_deep_nesting_is_an_error_not_a_crash(mcp):  # noqa: F811
	deep: dict = {}
	for _ in range(400):
		deep = {"a": deep}
	with unchanged(mcp):
		Client(mcp).error(
			"huf_page_create", surface="builder", idempotency_key="d", spec={**SPEC, "design": deep}
		)


# ------------------------------------------------------------------ partial writes
def test_failure_after_the_insert_leaves_no_page(mcp):  # noqa: F811
	def boom(doc, _action):
		if doc["doctype"] == "Builder Page" or pages(mcp):
			mcp.tables["Builder Page"]["half"] = doc  # the row reached the table before the save died
			raise RuntimeError("SELECT secret_column FROM tabUser; password=hunter2")

	mcp.fail_on = boom
	client = Client(mcp)
	error = client.error("huf_page_create", **arguments("huf_page_create"))
	assert pages(mcp) == {}, "the request commits, so the half-written page would stay"
	assert (
		"hunter2" not in json.dumps(error)
		and "tabUser" not in json.dumps(error)
		and "Traceback" not in json.dumps(error)
	)
	mcp.fail_on = None
	assert client.ok("huf_page_create", **arguments("huf_page_create"))["page"], (
		"a failed call must release its key"
	)


def test_failed_patch_restores_the_draft(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	before = json.dumps(pages(mcp)[made["page"]], default=str)

	def boom(doc, _action):
		pages(mcp)[made["page"]]["draft_blocks"] = "[]"
		raise RuntimeError("late")

	op = client.text_op(made["page"])
	mcp.fail_on = boom
	client.error("huf_page_patch", surface="builder", page=made["page"], revision=made["revision"], ops=[op])
	assert json.dumps(pages(mcp)[made["page"]], default=str) == before


# ------------------------------------------------------------------ idempotency
def test_replay_returns_the_first_page_only_for_the_same_spec(mcp):  # noqa: F811
	client = Client(mcp)
	first = client.create("same")
	again = client.create("same")
	assert again["page"] == first["page"] and again["idempotent_replay"] and len(pages(mcp)) == 1
	error = client.error(
		"huf_page_create",
		surface="builder",
		idempotency_key="same",
		spec={**SPEC, "title": "Other", "route": "other"},
	)
	assert error["code"] == "idempotency_conflict" and first["page"] not in json.dumps(error)
	assert len(pages(mcp)) == 1


def test_keys_of_other_users_and_credentials_are_separate(mcp):  # noqa: F811
	first = Client(mcp).create("shared")
	for client in (Client(mcp, user=OTHER, credential="key-2"), Client(mcp, credential="key-3")):
		error = client.error("huf_page_create", surface="builder", idempotency_key="shared", spec=SPEC)
		assert first["page"] not in json.dumps(error), "another credential received this one's result"
		assert error["code"] != "idempotency_conflict"


def test_replay_is_rechecked_after_access_is_lost(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create("lost")
	mcp.roles[SITE_USER] = ["Desk User"]
	assert made["page"] not in json.dumps(
		client.error("huf_page_create", surface="builder", idempotency_key="lost", spec=SPEC)
	)


# ------------------------------------------------------------------ what errors reveal
def test_errors_do_not_reveal_pages_to_a_user_without_access(mcp):  # noqa: F811
	made = Client(mcp).create(title="Confidential launch")
	low = Client(mcp, user=READER, credential="key-low")
	seen = []
	for page in (made["page"], "no-such-page"):
		for tool in ("huf_page_read", "huf_page_check", "huf_page_patch", "huf_page_publish"):
			error = low.error(tool, **arguments(tool, {"page": page, "revision": made["revision"]}))
			text = json.dumps(error)
			assert "Confidential" not in text and SITE_USER not in text and '"books"' not in text
			seen.append((tool, text.replace(page, "P")))
	assert seen[:4] == seen[4:], "the answer tells a stranger which pages exist"


def test_error_text_never_carries_internal_detail(mcp, monkeypatch):  # noqa: F811
	from huf.ai.deskai.builder_authoring import service

	def broken(*_a, **_k):
		raise KeyError("/home/frappe/sites/x/site_config.json db_password")

	for name in ("read", "check", "inspect", "validate"):
		monkeypatch.setattr(service, name, broken)
	client = Client(mcp)
	for tool in ("huf_page_read", "huf_page_check", "huf_page_inspect", "huf_page_validate"):
		text = json.dumps(client.error(tool, **arguments(tool)))
		assert "db_password" not in text and "/home" not in text


def test_reads_leave_no_rows(mcp):  # noqa: F811
	client = Client(mcp)
	made = client.create()
	with unchanged(mcp):
		for tool in (
			"huf_page_guide",
			"huf_page_inspect",
			"huf_page_validate",
			"huf_page_read",
			"huf_page_check",
		):
			client.raw(tool, **arguments(tool, made))
	assert mcp.tables[CONFIRMATION] == {}
	assert ALL
