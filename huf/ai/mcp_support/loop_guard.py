# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Refuse to read skills from this site's own MCP endpoint.

A Huf site that imports skills from itself (``/huf/api/v1/mcp``) or from its own Frappe MCP endpoint
(``/api/v2/mcp``) would turn its own published text into "remote" skills and could loop: a skill
imported from itself would be published again and imported again. Blocking the one hop is enough to
bound any Huf-to-Huf chain.

The URL is normalised before it is compared, so the spellings the HTTP client or the server would
fold into the same request do not get past the check: the scheme and host are lower-cased, a trailing
dot on the host is dropped, the host is converted to its IDNA form, and the path is percent-decoded,
has its ``.`` and ``..`` segments resolved, its duplicate slashes collapsed, its ``;parameters``
removed and its case and trailing slash ignored.

A URL is this site's own endpoint when that path is one of the site's endpoints and either:

* the host name is one of the names this site answers to (the site name, ``host_name`` and the host of
  the current request), ignoring the port: a Frappe bench serves every site on one port and tells
  them apart by the Host header, so ``mysite.localhost:8000`` and ``mysite.localhost:8001`` are the
  same site as far as Frappe is concerned; or
* the host is a literal loopback address (``localhost``, ``127.0.0.0/8``, ``::1``, also ``0.0.0.0``
  and the IPv4-mapped forms), because ``127.0.0.1`` cannot be told apart from this site.

Nothing else is refused. In particular another site on the same bench and port
(``other.localhost:8000`` from ``mysite.localhost:8000``) is a legitimate source and a host that only
shares a prefix with this one is a different host. A site that is reached by yet another name (a
proxy in front of it, a second bench) is not recognised; that is the limit of a host-name check.
Outside a site (no ``frappe.local.site``) there is no own site, so nothing is refused.

Only the configured URL is checked. Redirects cannot lead back here: the MCP SDK clients (mcp 1.30 and
2.3) and the failure probe do not follow them. The SSE transport is not a way around it either: the
guard runs before any transport is chosen, and Frappe's endpoint answers only POST.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import unquote, urlsplit

from huf.ai.mcp_support.resource_types import SkillDiscoveryError

OWN_MCP_PATHS = ("/huf/api/v1/mcp", "/api/v2/mcp")
# Forms socket.inet_aton accepts for an IPv4 address that ``ipaddress`` does not: 2130706433, 0x7f.1, 127.1
_LEGACY_IPV4 = re.compile(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}")


def _normalise_host(host) -> str:
	"""Lower-case host without port, brackets or trailing dot, in its ASCII (IDNA) form."""
	host = (host or "").strip().lower().rstrip(".")
	if not host:
		return ""
	try:
		return host.encode("idna").decode("ascii")
	except UnicodeError:  # an empty label or a label over 63 characters: compare what we have
		return host


def _split(value):
	"""``urlsplit`` of a URL or a bare ``host[:port]``; None when it cannot be parsed."""
	text = str(value or "").strip()
	if not text:
		return None
	try:
		parts = urlsplit(text if "://" in text else f"//{text}")
		parts.hostname  # noqa: B018 - raises ValueError for a bad bracketed host
		parts.port  # noqa: B018 - and for a port that is not a number
	except ValueError:
		return None
	return parts


def _host_of(value) -> str:
	parts = _split(value)
	return _normalise_host(parts.hostname) if parts else ""


def normalise_path(path: str) -> str:
	"""The path as the server would route it: decoded, dot-segments resolved, no empty segments."""
	segments: list[str] = []
	for segment in unquote(path or "").split("/"):
		segment = segment.split(";", 1)[0]
		if segment in ("", "."):
			continue
		if segment == "..":
			if segments:
				segments.pop()
			continue
		segments.append(segment)
	return "/" + "/".join(segments).lower()


def _is_loopback(host: str) -> bool:
	if host == "localhost":
		return True
	try:
		address = ipaddress.ip_address(host)
	except ValueError:
		if not _LEGACY_IPV4.fullmatch(host):
			return False
		try:
			address = ipaddress.ip_address(socket.inet_aton(host))
		except (OSError, ValueError):
			return False
	if address.version == 6 and address.ipv4_mapped:
		address = address.ipv4_mapped
	return address.is_loopback or address.is_unspecified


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


def own_endpoint_match(url) -> str | None:
	"""``"host"`` or ``"loopback"`` when ``url`` is this site's own MCP endpoint, else None."""
	parts = _split(url)
	if parts is None or normalise_path(parts.path) not in OWN_MCP_PATHS:
		return None
	own = _own_hosts()
	if not own:
		return None  # not running for a site: there is no "own" endpoint to loop back to
	host = _normalise_host(parts.hostname)
	if host in own:
		return "host"
	return "loopback" if _is_loopback(host) else None


def is_own_mcp_endpoint(url) -> bool:
	return own_endpoint_match(url) is not None


def check_not_own_endpoint(server_doc) -> None:
	"""Raise ``SkillDiscoveryError`` when the server record points at this site's own MCP endpoint."""
	match = own_endpoint_match(getattr(server_doc, "server_url", None))
	if match is None:
		return
	message = (
		"This MCP Server points at this site's own MCP endpoint. Huf does not import skills from "
		"itself: use the skills the site already has."
	)
	if match == "loopback":
		message += (
			" The address is a loopback address (localhost, 127.0.0.1, ::1), which cannot be told apart "
			"from this site: use the other server's own host name instead."
		)
	raise SkillDiscoveryError(message)
