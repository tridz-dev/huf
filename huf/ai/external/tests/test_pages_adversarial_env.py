"""Calls to the page tools as an MCP client makes them: through ``dispatch``, on the in-memory site."""

# ruff: noqa: S101, TRY003

from __future__ import annotations

import json
from types import SimpleNamespace

import frappe
import pytest

from huf.ai.deskai.tests.test_builder_adversarial_env import DB, SITE_USER, D, Site, install

FLAG = "huf_mcp_page_authoring"
ALL = ["mcp:read", "pages:read", "pages:write", "pages:publish"]
CONFIRMATION = "Agent Tool Confirmation"
OTHER = "second@example.com"
TOOLS = tuple(
	f"huf_page_{n}" for n in ("guide", "inspect", "validate", "create", "read", "patch", "check", "publish")
)
SPEC = {
	"route": "books",
	"title": "Catalogue",
	"archetype": "listing",
	"content": {"brand": "Acme"},
	"source": {
		"doctype": "Book",
		"fields": {"title": "title", "meta": ["author"]},
		"public_filter": {"published": 1},
	},
}


class Client:
	"""One credential of one user. Each call is one request: it commits if it returns normally."""

	def __init__(self, site, user=SITE_USER, scopes=ALL, credential="key-1", mode="api_key"):
		self.site = site
		self.context = SimpleNamespace(
			user=user, auth_mode=mode, credential_scopes=scopes, credential_id=credential, request_id="r1",
			credential_agent_restriction=None, credential_rate_limit=None,
		)  # fmt: skip

	def rpc(self, method, params=None):
		from huf.ai.external import dispatch

		self.site.user = self.context.user
		message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
		body = json.dumps(message, default=str).encode()
		frappe.request = SimpleNamespace(
			get_data=lambda cache=True: body, method="POST", path="/huf/api/v1/mcp", headers={}
		)
		try:
			return dispatch.handle_mcp_request(self.context)
		finally:
			frappe.request = None
			frappe.db.finish_request()
			self.site.set_user_calls.clear()

	def raw(self, tool, **arguments):
		return self.rpc("tools/call", {"name": tool, "arguments": arguments})

	@staticmethod
	def data(reply):
		"""Parsed payload of a tool result: structured, or the JSON text (plain text for the guide)."""
		result = reply["result"]
		if result.get("structuredContent") is not None:
			return result["structuredContent"]
		text = result["content"][0]["text"]
		return json.loads(text) if text.startswith("{") else {"text": text}

	def ok(self, tool, **arguments):
		reply = self.raw(tool, **arguments)
		assert "result" in reply and not reply["result"]["isError"], json.dumps(reply, default=str)[:1500]
		return self.data(reply)

	def error(self, tool, **arguments):
		"""The error of a refused call, whichever layer refused it."""
		reply = self.raw(tool, **arguments)
		if "error" in reply:
			return {"code": "rpc", **D(message=reply["error"]["message"])}
		assert reply["result"]["isError"], f"accepted: {json.dumps(reply, default=str)[:600]}"
		return self.data(reply)["error"]

	def create(self, key="k-1", **spec):
		return self.ok("huf_page_create", surface="builder", spec={**SPEC, **spec}, idempotency_key=key)

	def text_op(self, page, text="Changed"):
		tree = frappe.get_doc("Builder Page", page)
		blocks = json.loads(tree.draft_blocks or tree.blocks)
		stack = list(blocks if isinstance(blocks, list) else [blocks])
		while stack:
			block = stack.pop(0)
			if block.get("innerHTML") and not block.get("dataKey"):
				return {"op": "set_text", "block": block["blockId"], "text": text}
			stack += block.get("children") or []
		raise AssertionError("no text block")

	def park(self, made):
		reply = self.ok("huf_page_publish", surface="builder", page=made["page"], revision=made["revision"])
		assert reply["status"] == "approval_required" and reply["approval_id"]
		return reply["approval_id"]


def approve(site: Site, approval: str):
	"""What a signed-in person's click stores."""
	site.tables[CONFIRMATION][approval].update(
		state="approved", decided_at=site.clock, decided_by=site.user, decision="Approved"
	)


def pages(site: Site):
	return site.tables["Builder Page"]


@pytest.fixture
def mcp(monkeypatch):
	pytest.importorskip("huf.ai.external.pages.tools")
	pytest.importorskip("huf.ai.deskai.builder_authoring.service")
	site = Site()
	site.tables[CONFIRMATION] = {}
	site.roles[OTHER] = list(site.roles[SITE_USER])
	install(monkeypatch, site)
	from huf.ai import tool_confirmation  # its error classes derive from frappe's, so frappe comes first
	from huf.ai.tool_confirmation import hashing

	install(monkeypatch, site)  # again, for the names those modules have just imported
	for module in (tool_confirmation, hashing):  # time zone lookup needs a bench
		monkeypatch.setattr(module, "iso_utc", lambda value: str(value) if value else None)
	monkeypatch.setitem(frappe.conf, FLAG, 1)
	return site


def test_client_helper_commits_only_what_the_request_left(monkeypatch):
	site = install(monkeypatch, Site())
	ran = []
	frappe.db.after_commit.add(lambda: ran.append(1))
	frappe.db.finish_request()
	assert ran == [1] and isinstance(frappe.db, DB) and site.commits == 0
