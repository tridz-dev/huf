"""Guest scope for HTTP tools: a guest call stays on the tool's configured base URL origin.

The HTTP tool endpoints also rate-limit per caller and tool (session user, or IP for Guest;
on Frappe v15 the limit falls back to IP plus tool name).
"""

import frappe

from huf.ai.outbound.ssrf import extract_origin


def guest_denial(tool_info, url=None, *, redirect=False):
	"""Return a 403 error dict when a Guest call is out of scope, else None.

	With url=None this checks only that the tool has a base URL. A guest-allowed tool
	without one would let a guest make the server fetch any public URL.
	"""
	if frappe.session.user != "Guest":
		return None
	base_url = (tool_info.get("base_url") or "").strip()
	if not base_url:
		return {
			"success": False,
			"error": "This tool has no base URL configured, so guest access is not available.",
			"status_code": 403,
		}
	if url is not None and extract_origin(url) != extract_origin(base_url):
		prefix = "Redirect blocked: guest" if redirect else "Guest"
		return {
			"success": False,
			"error": f"{prefix} requests are limited to this tool's base URL.",
			"status_code": 403,
		}
	return None
