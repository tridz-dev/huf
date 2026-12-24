"""Adding a source of records to a page through the tools, on the real Builder engine and the in-memory site."""

# ruff: noqa: F811, S101

from __future__ import annotations

import json

from huf.ai.external.tests.test_pages_adversarial_env import (
	CONFIRMATION,
	SPEC,
	Client,
	approve,
	mcp,
	pages,
)

SOURCE = {**SPEC["source"], "fields": {"title": "author"}}


def test_create_answer_has_the_render_and_the_approval(mcp):
	made = Client(mcp).ok("huf_page_create", surface="builder", spec=SPEC, idempotency_key="a", publish=True)
	assert "rendered" in made and made["publish"]["status"] == "approval_required"
	assert not pages(mcp)[made["page"]].get("published")


def test_patch_with_a_source_reports_exposure_and_binds_it(mcp):
	client = Client(mcp)
	made = client.create()
	op = {"op": "insert_section", "section": {"kind": "collection", "id": "authors"}, "source": SOURCE}
	saved = client.ok(
		"huf_page_patch", surface="builder", page=made["page"], revision=made["revision"], ops=[op], publish=True
	)
	assert saved["data_waits_for_publish"] is False and len(saved["exposure"]["also"]) == 1
	approval = saved["publish"]["approval_id"]
	row = mcp.tables[CONFIRMATION][approval]
	assert json.loads(row["raw_args"])["arguments"]["exposure"]["also"] == saved["exposure"]["also"]
	assert "Data shown (2)" in row["summary"]
	approve(mcp, approval)
	args = {"surface": "builder", "page": made["page"], "revision": saved["revision"], "approval_id": approval}
	assert client.ok("huf_page_publish", **args)["status"] == "published"
	again = client.ok("huf_page_read", surface="builder", page=made["page"])
	more = {"op": "insert_section", "section": {"kind": "collection", "id": "more"}, "source": {**SOURCE, "limit": 3}}
	live = client.ok("huf_page_patch", surface="builder", page=made["page"], revision=again["revision"], ops=[more])
	assert live["data_waits_for_publish"] is True


def test_guide_and_inspect_say_why_a_doctype_is_refused(mcp):
	client = Client(mcp)
	found = client.ok("huf_page_inspect", surface="builder", doctypes=["Book", "User", "Bok"])
	good, denied, unknown = found["doctypes"]
	assert good["fields"] and "pages" in found and "design" in found
	assert denied["error"]["code"] == "sensitive_doctype" and denied["error"]["fix"]
	assert unknown["error"]["code"] == "unknown_doctype" and "Book" in unknown["error"]["allowed"]
	text = client.ok("huf_page_guide", surface="builder", doctypes=["Book"])["text"]
	assert "## Example" in text and '"doctype":"Book"' in text
