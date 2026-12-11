# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Refuse to read skills from this site's own MCP endpoint.

A Huf site that imports skills from itself (``/huf/api/v1/mcp``) or from its own Frappe MCP endpoint
(``/api/v2/mcp``) would turn its own published text into "remote" skills and could loop: a skill
imported from itself would be published again and imported again. Blocking the one hop is enough to
bound any Huf-to-Huf chain.

The test is on the host name, ignoring the port: a Frappe bench serves every site on one port and
tells them apart by the Host header, so ``mysite.localhost:8000`` and ``mysite.localhost:8001`` are
the same site as far as Frappe is concerned. A site reached by a different name (another bench, a
proxy in front of it) is not recognised; that is the limit of a host-name check.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from huf.ai.mcp_support.resource_types import SkillDiscoveryError

OWN_MCP_PATHS = ("/huf/api/v1/mcp", "/api/v2/mcp")


def _host_of(value) -> str:
	text = str(value or "").strip()
	if not text:
		return ""
	return (urlsplit(text if "://" in text else f"//{text}").hostname or "").lower()


def _own_hosts() -> set[str]:
	"""Host names this site answers to: the site name, ``host_name`` config and the current request."""
	import frappe

	hosts = set()
	for getter in (
		lambda: frappe.local.site,
		lambda: frappe.conf.get("host_name"),
		lambda: frappe.request.host,
	):
		try:
			hosts.add(_host_of(getter()))
		except Exception:  # noqa: BLE001, S110 - no site or no request: nothing to add
			pass
	hosts.discard("")
	return hosts


def is_own_mcp_endpoint(url) -> bool:
	parts = urlsplit(str(url or "").strip())
	path = "/" + (parts.path or "").strip("/").lower()
	return path in OWN_MCP_PATHS and (parts.hostname or "").lower() in _own_hosts()


def check_not_own_endpoint(server_doc) -> None:
	"""Raise ``SkillDiscoveryError`` when the server record points at this site's own MCP endpoint."""
	url = getattr(server_doc, "server_url", None)
	if is_own_mcp_endpoint(url):
		raise SkillDiscoveryError(
			"This MCP Server points at this site's own MCP endpoint. Huf does not import skills from "
			"itself: use the skills the site already has."
		)
