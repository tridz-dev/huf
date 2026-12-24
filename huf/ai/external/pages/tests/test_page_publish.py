# ruff: noqa: S101
"""Publishing: parked for a person, bound to the exact draft, and never decided by the credential that asked."""

import json

import pytest

from huf.ai.external.pages.tests.test_page_tools_studio import PAGE, make, text_block


@pytest.fixture
def draft(client):
	made = make(client)
	return {"surface": "studio", "page": made["page"], "revision": made["revision"]}


def decide(client, approval, approve=True, headers=None):
	"""A person in a browser: a session, no credential header."""
	client.site.request, client.site.headers = object(), headers or {}
	try:
		return client.confirmation.decide(approval, approve)
	finally:
		client.site.request, client.site.headers = None, {}


def stored(client, page):
	return client.site.db.rows("Studio Page")[page]


def test_publish_waits_for_a_person_and_then_publishes_once(client, draft):
	asked = client.call("publish", **draft)
	assert (asked["status"], asked["guest_visible"]) == ("approval_required", False)
	assert not stored(client, draft["page"]).get("published")
	assert client.call("publish", **draft)["approval_id"] == asked["approval_id"], "asking twice parks once"
	waiting = client.call("publish", approval_id=asked["approval_id"], **draft)
	assert waiting["status"] == "approval_pending"
	decide(client, asked["approval_id"])
	assert not stored(client, draft["page"]).get("published"), "approving alone publishes nothing"
	done = client.call("publish", approval_id=asked["approval_id"], **draft)
	assert (done["status"], done["verified"], done["build"]) == ("published", "stored", "queued")
	assert stored(client, draft["page"])["published"] == 1
	assert client.site.queued[0][1]["enqueue_after_commit"] is True
	assert client.call("check", surface="studio", page=draft["page"])["build"] == "queued"
	assert client.call("publish", approval_id=asked["approval_id"], **draft)["already_done"]
	assert [e["event"] for e in client.site.events].count("page_publish") == 1


def test_a_used_approval_answers_only_for_what_it_published(client, draft):
	asked = client.call("publish", **draft)
	decide(client, asked["approval_id"])
	client.call("publish", approval_id=asked["approval_id"], **draft)
	other = make(client, {**PAGE, "app": "new:Other desk"}, key="other")
	for changed in ({"page": other["page"], "revision": other["revision"]}, {"revision": other["revision"]}):
		assert client.refused("publish", approval_id=asked["approval_id"], **{**draft, **changed})["code"] != "published"


def test_a_credential_cannot_decide(client, draft):
	asked = client.call("publish", **draft)
	for header in ("X-Huf-Api-Key", "X-Huf-Authorization", "Authorization"):
		with pytest.raises(client.confirmation.Forbidden):
			decide(client, asked["approval_id"], headers={header: "x"})
	assert client.call("publish", approval_id=asked["approval_id"], **draft)["status"] == "approval_pending"


def test_an_edit_voids_a_pending_and_a_given_approval(client, draft):
	edit = lambda revision, text: client.call(  # noqa: E731
		"patch", surface="studio", page=draft["page"], revision=revision,
		ops=[{"op": "set_text", "block": text_block(client, draft["page"]), "text": text}],
	)["revision"]
	asked = client.call("publish", **draft)
	revision = edit(draft["revision"], "One")
	with pytest.raises(client.confirmation.ArgsChanged):
		decide(client, asked["approval_id"])
	again = {**draft, "revision": revision}
	second = client.call("publish", **again)
	decide(client, second["approval_id"])
	latest = {**draft, "revision": edit(revision, "Two")}
	assert client.refused("publish", approval_id=second["approval_id"], **again)["code"] == "stale_revision"
	error = client.refused("publish", approval_id=second["approval_id"], **latest)
	assert error["code"] == "approval_args_mismatch"
	assert not stored(client, draft["page"]).get("published")


def test_a_change_the_revision_does_not_show_is_caught_by_the_digest(client, draft):
	asked = client.call("publish", **draft)
	decide(client, asked["approval_id"])
	stored(client, draft["page"])["resources"][0]["filters"] = {}
	stored(client, draft["page"])["resources"][0]["fields"] = ["internal_note"]
	error = client.refused("publish", approval_id=asked["approval_id"], **draft)
	assert error["code"] == "approval_args_mismatch"


def test_approval_belongs_to_the_credential_that_asked(client, draft):
	asked = client.call("publish", **draft)
	decide(client, asked["approval_id"])
	other = client.context(credential="key-2")
	assert client.refused("publish", other, approval_id=asked["approval_id"], **draft)["code"] == "approval_args_mismatch"


def test_denied_and_switched_off(client, draft):
	asked = client.call("publish", **draft)
	decide(client, asked["approval_id"], approve=False)
	assert client.refused("publish", approval_id=asked["approval_id"], **draft)["code"] == "approval_not_usable"
	asked = client.call("publish", **draft)
	client.site.conf["huf_mcp_page_authoring"] = 0
	with pytest.raises(client.confirmation.RoleDenied):
		decide(client, asked["approval_id"])


def test_failed_publish_rolls_back_and_closes_the_approval(client, draft, monkeypatch):
	asked = client.call("publish", **draft)
	decide(client, asked["approval_id"])

	def not_promoted(page, review):
		raise RuntimeError("boom")

	monkeypatch.setattr(client.studio_publish.native, "_require_promoted", not_promoted)
	assert client.refused("publish", approval_id=asked["approval_id"], **draft)["code"] == "execution_failed"
	assert not stored(client, draft["page"]).get("published")
	assert client.site.db.rows("Agent Tool Confirmation")[asked["approval_id"]]["state"] == "failed"


def test_card_tells_the_person_what_goes_live(client, draft):
	asked = client.call("publish", **draft)
	row = client.site.db.rows("Agent Tool Confirmation")[asked["approval_id"]]
	summary = json.loads(row["summary"])
	assert row["tool"] == "mcp_capability:@pages.publish"
	assert summary["action"] == "Publish page: Open requests"
	for text in ("Address: /service-desk", "Visible to guests: no", "Preview: /dev/service-desk", "Service Request"):
		assert text in summary["sample"]
	public = client.publish.build_summary({"arguments": {"title": "T", "guest_visible": True, "custom_code": True}})
	assert "anyone on the internet" in public["sample"] and "custom code" in public["sample"]


def test_unknown_reserved_approval_is_refused(client):
	from types import SimpleNamespace

	row = SimpleNamespace(user="u", tool="mcp_capability:@other", raw_args="{}")
	from importlib import import_module

	with pytest.raises(client.site.PermissionError):
		import_module("huf.ai.external.invoke").recheck_for_decision(row, "u")


def test_build_job_records_its_end(client):
	client.site.db.rows("Studio App")["desk"] = {"name": "desk", "doctype": "Studio App"}
	client.studio_publish.native._build_app = lambda app: "built"
	client.studio_publish.build_app("desk")
	assert client.studio_publish.build_state("desk") == "built"


# --------------------------------------------------------------------- publish: true and wait_seconds
def test_create_can_ask_for_publishing_in_the_same_call(client):
	made = make(client, publish=True)
	asked = made["publish"]
	assert asked["status"] == "approval_required" and not stored(client, made["page"]).get("published")
	again = make(client, publish=True)
	assert again["idempotent_replay"] and again["publish"]["approval_id"] == asked["approval_id"]
	decide(client, asked["approval_id"])
	args = {"surface": "studio", "page": made["page"], "revision": made["revision"]}
	assert client.call("publish", approval_id=asked["approval_id"], **args)["status"] == "published"


def test_every_page_of_an_app_gets_its_own_approval(client):
	common = {k: v for k, v in PAGE.items() if k != "app"}
	spec = {"app": "new:Desk", "pages": [common, {**common, "title": "Second", "route": "/second"}]}
	asked = make(client, spec, publish=True)["publish"]
	assert len({a["approval_id"] for a in asked}) == len({a["page"] for a in asked}) == 2


def test_asking_to_publish_needs_the_scope_before_anything_is_written(client, draft):
	writer = client.context(scopes=("mcp:read", "pages:read", "pages:write"))
	call = {"surface": "studio", "spec": {**PAGE, "app": "new:Other"}, "idempotency_key": "n", "publish": True}
	assert client.refused("create", writer, **call)["code"] == "scope_missing"
	ops = [{"op": "set_text", "block": text_block(client, draft["page"]), "text": "x"}]
	assert client.refused("patch", writer, ops=ops, publish=True, **draft)["code"] == "scope_missing"
	assert len(client.site.db.rows("Studio App")) == 1
	assert client.refused("patch", ops=ops, publish=True, dry_run=True, **draft)["code"] == "invalid_arguments"
	assert not client.site.db.rows("Agent Tool Confirmation")
	saved = client.call("patch", ops=ops, publish=True, **draft)
	assert saved["publish"]["status"] == "approval_required"


def test_a_failed_request_keeps_the_draft(client, monkeypatch):
	def broken(*args, **kwargs):
		raise RuntimeError("secret")

	monkeypatch.setattr(client.publish, "_park", broken)
	made = make(client, publish=True)
	assert made["publish"]["error"]["code"] == "execution_failed" and "secret" not in str(made)
	assert client.site.db.committed["Studio Page"][made["page"]]


def test_waiting_returns_as_soon_as_a_person_decides_and_holds_no_transaction(client, draft, monkeypatch):
	asked = client.call("publish", **draft)["approval_id"]
	db, log = client.site.db, []
	for name in ("get_value", "commit"):
		real = getattr(db, name)
		monkeypatch.setattr(db, name, lambda *a, _real=real, _name=name, **k: (log.append((_name, k)), _real(*a, **k))[1])

	def sleep(seconds):
		assert log[-1][0] == "commit" and not any(k.get("for_update") for _, k in log)
		log.append(("sleep", {}))
		if [name for name, _ in log].count("sleep") == 3:
			decide(client, asked)

	monkeypatch.setattr(client.publish.time, "sleep", sleep)
	done = client.call("publish", approval_id=asked, wait_seconds=20, **draft)
	assert done["status"] == "published" and [name for name, _ in log].count("sleep") == 3


def test_waiting_ends_on_time_once_per_credential_and_not_for_strangers(client, draft, monkeypatch):
	asked = client.call("publish", **draft)["approval_id"]
	clock = {"now": 0.0}
	monkeypatch.setattr(client.publish.time, "monotonic", lambda: clock["now"])
	monkeypatch.setattr(client.publish.time, "sleep", lambda s: clock.update(now=clock["now"] + s))
	assert client.call("publish", approval_id=asked, wait_seconds=5, **draft)["status"] == "approval_pending"
	assert clock["now"] == 5
	slot = client.site.cache.make_key("huf:mcp-pages:wait:manager@example.com:key-1")
	client.site.cache.set(slot, "1")
	client.call("publish", approval_id=asked, wait_seconds=5, **draft)
	assert clock["now"] == 5, "a second waiting call of the credential does not wait"
	client.site.cache.delete(slot)
	assert client.refused("publish", approval_id="nope", wait_seconds=20, **draft)["code"] == "approval_not_found"
	assert clock["now"] == 5
	assert client.refused("publish", approval_id=asked, wait_seconds=21, **draft)["code"] == "invalid_arguments"


def test_every_source_of_a_page_is_bound_and_on_the_card(client):
	more = {"doctype": "Teacher", "fields": ["full_name"], "filter": {"status": ["in", ["Active", "Guest"]]}, "all_public": False}
	review = {
		"page": "p", "title": "T", "guest_visible": True,
		"exposure": {"doctype": "Course", "fields": ["title"], "filter": {"published": 1}, "matching_records": 4, "also": [more]},
	}  # fmt: skip
	bound = client.publish._arguments("builder", review)
	assert bound["exposure"]["also"] == [more] and "matching_records" not in bound["exposure"]
	card = client.publish.build_summary({"arguments": bound})["sample"]
	for text in ("Course: title", "where published = 1", "Teacher: full_name", "where status in Active, Guest"):
		assert text in card
	unknown = client.publish._arguments("builder", {**review, "exposure": {"unknown": True, "also": [more]}})
	assert "hand-written" in client.publish.build_summary({"arguments": unknown})["sample"]
