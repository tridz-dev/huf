# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Site-config allowlist of sandbox Graph emulator hosts (``whatsapp_sandbox_graph_hosts``)."""

from __future__ import annotations

from urllib.parse import urlparse

import frappe

from huf.ai.sandbox_graph.hosts import SANDBOX_GRAPH_HOSTS_KEY, _split, site_file_hosts


def sandbox_graph_hosts() -> set[str]:
	"""``host`` / ``host:port`` entries of the site-config key (a list or a comma string), live, plus the process's config.

	Only a System Manager (API) or someone who can edit ``site_config.json`` can add a host, so a gateway admin
	cannot aim the access token at an arbitrary server. Absent or empty means no sandbox host (the default).
	"""
	return _split(frappe.conf.get(SANDBOX_GRAPH_HOSTS_KEY)) | site_file_hosts()


def is_sandbox_graph_url(url: str) -> bool:
	"""True for an ``http(s)`` URL, without embedded credentials, whose ``host[:port]`` is on the allowlist."""
	parsed = urlparse(url)
	if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
		return False
	return parsed.netloc.lower() in sandbox_graph_hosts()
