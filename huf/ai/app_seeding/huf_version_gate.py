# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Compat gate for an app manifest's ``required_huf_version`` (split out of apps_loader)."""

import frappe


def check_required_huf_version(spec: str) -> str | None:
	"""Compat gate for ``required_huf_version`` (T08-PR9).

	Enforced only when ``huf_plugin_registry_enabled`` is on. A bare version
	means ">=" that version. Unparsable specs are tolerated (no gate). Returns
	an error message when the running HUF version is outside the range.
	"""
	spec = (spec or "").strip()
	if not spec or not frappe.conf.get("huf_plugin_registry_enabled"):
		return None
	from huf.ai.plugins import manifest as plugin_manifest
	from huf.ai.plugins.lifecycle import running_huf_version

	if plugin_manifest.parse_semver(spec):
		spec = f">={spec}"
	running = running_huf_version()
	if plugin_manifest.satisfies(running, spec) is False:
		return f"requires HUF {spec}, running {running}"
	return None
