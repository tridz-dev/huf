# ruff: noqa: S101
import json
from importlib import import_module
from types import SimpleNamespace

import pytest

from huf.ai.external.pages.tests import fake_site

ALL = ("mcp:read", "pages:read", "pages:write", "pages:publish")
_MODULES = {
	"dispatch": "huf.ai.external.dispatch",
	"tools": "huf.ai.external.pages.tools",
	"guide": "huf.ai.external.pages.guide",
	"spec": "huf.ai.external.pages.studio_spec",
	"studio": "huf.ai.external.pages.studio",
	"studio_publish": "huf.ai.external.pages.studio_publish",
	"publish": "huf.ai.external.pages.publish",
	"builder": "huf.ai.external.pages.builder",
	"confirmation": "huf.ai.tool_confirmation",
	"skill": "huf.ai.external.pages.skill",
	"errors": "huf.ai.external.pages.errors",
}


class Client:
	"""An MCP client of the fake site: one credential, every call through ``dispatch.handle_message``."""

	def __init__(self, site, modules):
		self.site = site
		self.__dict__.update(modules)

	def context(self, user=fake_site.ADMIN, scopes=ALL, credential="key-1", mode="api_key"):
		self.site.session.user = user
		return SimpleNamespace(
			user=user, auth_mode=mode, credential_id=credential, credential_scopes=scopes, request_id="r"
		)

	def rpc(self, method, context=None, **params):
		message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
		reply = self.dispatch.handle_message(context or self.context(), message)
		self.site.db.commit()  # Frappe commits every request that returns normally, refusals included
		return reply

	def raw(self, name, context=None, **arguments):
		return self.rpc("tools/call", context, name=f"huf_page_{name}", arguments=arguments)["result"]

	def call(self, name, context=None, **arguments):
		result = self.raw(name, context, **arguments)
		assert not result["isError"], result["content"][0]["text"]
		text = result["content"][0]["text"]
		return text if name == "guide" else json.loads(text)

	def refused(self, name, context=None, **arguments):
		result = self.raw(name, context, **arguments)
		assert result["isError"], result
		return json.loads(result["content"][0]["text"])["error"]


@pytest.fixture(scope="module")
def _installed():
	with fake_site.installed() as site:
		yield site, {name: import_module(path) for name, path in _MODULES.items()}


@pytest.fixture
def client(_installed):
	site, modules = _installed
	site.reset()
	return Client(site, modules)
