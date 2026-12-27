# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The sandbox Graph host allowlist: live read of the site file, and its management without editing ``site_config.json`` by hand (System Manager only).

The list lives in the same site-config key the operator can set, so both ways agree and every process sees a change
at once (see ``site_file_hosts``). Entries are ``host`` or ``host:port`` only: no scheme, path or
credentials, and never a link-local address (the cloud metadata service).
"""

from __future__ import annotations

import ipaddress
import re

import frappe
from frappe import _

SANDBOX_GRAPH_HOSTS_KEY = "whatsapp_sandbox_graph_hosts"


def _split(raw) -> set[str]:
	if not raw:
		return set()
	items = raw.split(",") if isinstance(raw, str) else list(raw) if isinstance(raw, (list, tuple, set)) else [raw]
	return {str(item).strip().lower() for item in items if str(item or "").strip()}


_FILE_CACHE: dict[str, tuple[int, set[str]]] = {}


def site_file_hosts() -> set[str]:
	"""Hosts in this site's ``site_config.json``, read again whenever the file changes.

	``frappe.conf`` is read once per web worker, so a host added while the site runs (by the sandbox hosts API or by
	an operator) would only show after a restart; the file's modification time is checked on every call instead.
	"""
	import json
	import os

	try:
		path = frappe.get_site_path("site_config.json")
		stamp = os.stat(path).st_mtime_ns
	except (OSError, RuntimeError, AttributeError):
		return set()
	cached = _FILE_CACHE.get(path)
	if cached and cached[0] == stamp:
		return set(cached[1])
	try:
		with open(path) as handle:
			hosts = _split((json.load(handle) or {}).get(SANDBOX_GRAPH_HOSTS_KEY))
	except (OSError, ValueError, AttributeError):
		return set()
	_FILE_CACHE[path] = (stamp, hosts)
	return set(hosts)


_HOST = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9._-]*[a-z0-9])?(:\d{1,5})?$")
MAX_HOSTS = 50


def _require_admin() -> None:
	user = frappe.session.user
	if user != "Administrator" and "System Manager" not in frappe.get_roles(user):
		frappe.throw(_("Only a System Manager can manage the sandbox Graph hosts."), frappe.PermissionError)


def normalise_host(value) -> str:
	host = str(value or "").strip().lower()
	if not _HOST.match(host):
		frappe.throw(_("A sandbox host is a host name or IP address with an optional port, for example emulator.internal:8660."))
	name, _sep, port = host.partition(":")
	if port and not 0 < int(port) < 65536:
		frappe.throw(_("The port must be between 1 and 65535."))
	try:
		if ipaddress.ip_address(name).is_link_local:
			frappe.throw(_("A link-local address cannot be a sandbox host."))
	except ValueError:
		pass
	return host


def list_hosts() -> dict:
	_require_admin()
	managed = site_file_hosts()
	return {"hosts": [{"host": h, "managed": h in managed} for h in sorted(_split(frappe.conf.get(SANDBOX_GRAPH_HOSTS_KEY)) | managed)]}


def _write(hosts: set[str]) -> None:
	from frappe.installer import update_site_config

	update_site_config(SANDBOX_GRAPH_HOSTS_KEY, sorted(hosts), site_config_path=frappe.get_site_path("site_config.json"))


def add_host(host) -> dict:
	_require_admin()
	host = normalise_host(host)
	current = site_file_hosts()
	if host not in current:
		if len(current) >= MAX_HOSTS:
			frappe.throw(_("At most {0} sandbox hosts can be listed.").format(MAX_HOSTS))
		_write(current | {host})
	return list_hosts()


def remove_host(host) -> dict:
	_require_admin()
	host = str(host or "").strip().lower()
	current = site_file_hosts()
	if host in current:
		_write(current - {host})
	elif host in _split(frappe.conf.get(SANDBOX_GRAPH_HOSTS_KEY)):
		frappe.throw(_("{0} comes from the server configuration, not from this list, so it cannot be removed here.").format(host))
	return list_hosts()
