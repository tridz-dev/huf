"""Shared validation for configured HTTP API base URLs."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import frappe
from frappe import _


_BLOCKED_NETWORKS = tuple(
	ipaddress.ip_network(net)
	for net in (
		"0.0.0.0/8",
		"10.0.0.0/8",
		"100.64.0.0/10",
		"127.0.0.0/8",
		"169.254.0.0/16",
		"172.16.0.0/12",
		"192.168.0.0/16",
		"::/96",
		"::1/128",
		"64:ff9b::/96",
		"2002::/16",
		"fc00::/7",
		"fe80::/10",
	)
)


_LOOPBACK_LITERALS = ("127.0.0.1", "::1")


def _parse_ip(hostname: str):
	"""Parse an IP literal, unwrapping IPv4-mapped IPv6 (::ffff:a.b.c.d) to its IPv4 form."""
	try:
		ip_addr = ipaddress.ip_address(hostname)
	except ValueError:
		# Legacy numeric IPv4 forms (2130706433, 0x7f000001, 127.1) that getaddrinfo still resolves.
		try:
			ip_addr = ipaddress.ip_address(socket.inet_aton(hostname))
		except (OSError, ValueError):
			return None
	mapped = getattr(ip_addr, "ipv4_mapped", None)
	return mapped if mapped is not None else ip_addr


def _is_blocked_ip(ip_addr) -> bool:
	return any(ip_addr.version == net.version and ip_addr in net for net in _BLOCKED_NETWORKS)


def validate_api_base_url(api_base_url: str | None, allow_private: bool = False) -> None:
	"""Reject unsafe API targets while permitting local development endpoints.

	HTTP/HTTPS only. The loopback names localhost, 127.0.0.1 and ::1 are allowed over either scheme. Private, link-local, CGNAT (100.64/10),
	unspecified (0.0.0.0) and IPv4-mapped IPv6 forms of those are rejected unless
	allow_private, and remote hosts require HTTPS.

	When allow_private is True, private/loopback IPs and HTTP scheme are accepted
	for any host. This is intended for local LLM deployments only.

	Hostname DNS resolution is not performed here (save-time validation stays offline).
	Connection-time protection lives in ``resolve_public_address``, which the HTTP
	transport calls for non-local providers.
	"""
	if not api_base_url:
		return

	parsed = urlparse(api_base_url)
	if parsed.scheme not in ("http", "https"):
		frappe.throw(
			_("Only HTTP and HTTPS schemes are allowed for API Base URL. Got: {0}").format(parsed.scheme)
		)
	if not parsed.hostname:
		frappe.throw(_("Invalid API Base URL: no hostname found"))

	hostname = parsed.hostname.lower()
	ip_addr = _parse_ip(hostname)

	# The loopback names are reachable for any provider; everything else (other 127/8,
	# private, link-local, CGNAT, unspecified, IPv4-mapped forms of those) needs
	# a local provider.
	if hostname == "localhost" or hostname in _LOOPBACK_LITERALS:
		return
	if allow_private:
		return

	if ip_addr is not None and _is_blocked_ip(ip_addr):
		frappe.throw(
			_("API Base URL cannot point to private or internal IP addresses. Got: {0}").format(api_base_url)
		)
	# A hostname that resolves to a private IP is caught at connection time (resolve_public_address).

	if parsed.scheme == "http":
		frappe.throw(
			_("HTTP scheme is only allowed for localhost (127.0.0.1 or ::1). "
			  "For remote hosts, use HTTPS. Got: {0}").format(api_base_url)
		)


def is_loopback_host(host: str) -> bool:
	return host.lower().rstrip(".") == "localhost" or host.strip("[]") in _LOOPBACK_LITERALS


class PrivateAddressError(ValueError):
	"""A hostname resolved to a blocked (private, loopback, link-local...) address."""


def resolve_public_address(host: str, port: int) -> str:
	"""Resolve ``host`` and return one address that is safe to connect to.

	Every address the name resolves to must be public: if any is blocked the call
	raises ``PrivateAddressError``. The caller connects to the returned IP, so the
	checked address is the one used (no second lookup to race against).
	"""
	# The loopback names are allowed for every provider (same rule as validate_api_base_url).
	if is_loopback_host(host):
		return host
	infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
	addresses = []
	for info in infos:
		ip_addr = _parse_ip(info[4][0])
		if ip_addr is None or _is_blocked_ip(ip_addr):
			raise PrivateAddressError(f"{host} resolves to a private or internal address")
		addresses.append(info[4][0])
	if not addresses:
		raise PrivateAddressError(f"{host} did not resolve")
	return addresses[0]
