"""Resolve a bulk-source host once, validate every address, and hand back one IP to connect to.

Checking a hostname and then connecting by hostname lets DNS answer twice with different
records (rebinding). Callers here connect to the returned address instead.
"""

from __future__ import annotations

import ipaddress
import socket

import frappe
from frappe import _


def _resolve(host: str, port: int) -> list[str]:
	infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
	return list(dict.fromkeys(info[4][0] for info in infos))


def _is_public(ip: str) -> bool:
	try:
		return ipaddress.ip_address(ip.split("%")[0]).is_global
	except ValueError:
		return False


def _trusted(host: str) -> bool:
	from huf.ai.knowledge.api.connection import _allowed_hosts

	return host.lower() in _allowed_hosts()


def resolve_pinned_ip(host: str, port: int = 443, resolver=None) -> str:
	"""Return one validated IP for ``host``. Refuses if any resolved address is non-public
	(unless the admin allowlist trusts the host)."""
	from huf.ai.knowledge.api.connection import BLOCKED

	host = (host or "").strip().strip("[]")
	if not host:
		frappe.throw(_(BLOCKED), frappe.ValidationError)
	try:
		ipaddress.ip_address(host)
		addresses = [host]
	except ValueError:
		try:
			addresses = (resolver or _resolve)(host, port)
		except OSError:
			frappe.throw(_(BLOCKED), frappe.ValidationError)
	if not addresses:
		frappe.throw(_(BLOCKED), frappe.ValidationError)
	if not _trusted(host) and not all(_is_public(a) for a in addresses):
		frappe.throw(_(BLOCKED), frappe.ValidationError)
	return addresses[0]
