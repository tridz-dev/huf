"""Studio over MCP: a "draft" edit must never change what a published page serves."""

# ruff: noqa: S101

from __future__ import annotations

import json

import frappe
import pytest

pytest.importorskip("huf.ai.external.pages.tools")
pytest.importorskip("huf.ai.external.pages.studio")

from huf.ai.deskai.tests.test_builder_adversarial_env import unchanged
from huf.ai.external.tests.test_pages_adversarial_env import Client, mcp

FILTER = {"op": "set_filter", "resource": "books", "filters": {"published": 0}}
TEXT = {"op": "set_text", "block": "t1", "text": "New"}
TREE = [{"componentId": "root", "componentName": "div", "children": [
	{"componentId": "t1", "componentName": "TextBlock", "componentProps": {"text": "Old"}}
]}]  # fmt: skip


@pytest.fixture
def studio(mcp, monkeypatch):  # noqa: F811
	"""One Studio page and app; the draft engine records what it was asked to apply."""
	from huf.ai.deskai.restore import studio_draft

	can = mcp.can
	mcp.can = lambda doctype, *a, **k: (
		True if doctype in ("Studio App", "Studio Page") else can(doctype, *a, **k)
	)
	mcp.put("Studio App", "shop", route="shop", app_title="Shop", is_standard=0)
	rows = [
		{
			"resource_name": "books",
			"resource_type": "Document List",
			"document_type": "Book",
			"filters": '{"published": 1}',
		}
	]
	mcp.put("Studio Page", "p1", studio_app="shop", page_title="Books", route="/books", published=1, is_standard=0,
		allow_guest=0, blocks=json.dumps(TREE), draft_blocks=None, resources=rows, variables=[])  # fmt: skip
	monkeypatch.setattr(studio_draft, "studio_draft_supported", lambda: True)
	exists = frappe.db.exists
	monkeypatch.setattr(
		frappe.db,
		"exists",
		lambda dt, name=None, **k: (
			name if (dt, name) == ("DocType", "Studio Page") else exists(dt, name, **k)
		),
		raising=False,
	)
	mcp.applied = []
	monkeypatch.setattr(studio_draft, "preview_patch", lambda payload: [{"preview": len(payload["ops"])}])

	def apply(payload):
		mcp.applied.append(payload)
		return {"known_modified": str(mcp.tables["Studio Page"]["p1"]["modified"])}

	monkeypatch.setattr(studio_draft, "apply_patch_to_draft", apply)
	return mcp


def patch(client, ops, **kw):
	revision = str(client.site.tables["Studio Page"]["p1"]["modified"])
	return {"surface": "studio", "page": "p1", "revision": revision, "ops": ops, **kw}


@pytest.mark.parametrize(
	"ops",
	[
		[FILTER],
		[TEXT, FILTER],
		[FILTER, TEXT],
		[{**FILTER, "target": "books"}],
		[{**FILTER, "block": "books"}],
	],
)
@pytest.mark.parametrize("dry_run", [False, True])
def test_filter_changes_on_a_published_page_are_refused(studio, ops, dry_run):
	client = Client(studio)
	with unchanged(studio):
		error = client.error("huf_page_patch", **patch(client, ops, dry_run=dry_run))
	assert error["code"] == "unsupported" and studio.applied == []


def test_filter_changes_on_an_unpublished_page_reach_the_engine(studio):
	studio.tables["Studio Page"]["p1"]["published"] = 0
	client = Client(studio)
	client.raw("huf_page_patch", **patch(client, [FILTER]))
	assert [op["op"] for payload in studio.applied for op in payload["ops"]] == ["set_filter"]


@pytest.mark.parametrize("doctype", ["Studio Page", "Studio App"])
def test_file_backed_pages_are_refused(studio, doctype):
	next(iter(studio.tables[doctype].values()))["is_standard"] = 1
	client = Client(studio)
	with unchanged(studio):
		client.error("huf_page_patch", **patch(client, [TEXT]))
	assert studio.applied == []


def test_stale_revision_never_reaches_the_engine(studio):
	client = Client(studio)
	assert (
		client.error("huf_page_patch", **{**patch(client, [TEXT]), "revision": "2020-01-01"})["code"]
		== "stale_revision"
	)
	assert studio.applied == []


def test_new_studio_app_needs_system_manager(studio):
	from huf.ai.external.pages import studio as adapter
	from huf.ai.external.pages.errors import PageError

	with pytest.raises(PageError) as caught:
		adapter._require_new_app()
	assert caught.value.code == "permission_denied"
	studio.roles[studio.user].append("System Manager")
	adapter._require_new_app()
