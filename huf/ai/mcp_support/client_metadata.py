"""Guest endpoint serving this site's OAuth Client ID Metadata Document (MCP 2025-11-25, CIMD).

The authorization server fetches the document at the URL used as client_id; it is public by design and
contains no secrets. It is only served for an https site with a configured ``host_name``: the origin never
comes from the request Host header, because a CIMD client_id must be an https URL the operator controls.
"""

import urllib.parse

import frappe

from huf.ai.mcp_support import oauth_security as sec
from huf.ai.mcp_support import registration


def site_origin_and_callback() -> tuple[str, str]:
	"""(origin, redirect_uri) for the default callback, from the configured host_name only.

	Raises ValueError when host_name is unset or the site is not https.
	"""
	host_name = str(frappe.conf.get("host_name") or "").strip()
	if not host_name:
		raise ValueError("Client ID Metadata Documents need host_name to be configured.")
	base = host_name if "//" in host_name else f"https://{host_name}"
	callback = sec.redirect_uri(None, base, host_name)
	parsed = urllib.parse.urlparse(callback)
	if parsed.scheme != "https":
		raise ValueError("Client ID Metadata Documents need an https site.")
	return f"{parsed.scheme}://{parsed.netloc}", callback


def _verify_https_site() -> tuple[str, str]:
	try:
		return site_origin_and_callback()
	except ValueError:
		frappe.throw("Client metadata is only available on an https site with host_name configured.", frappe.DoesNotExistError)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def client_metadata_document():
	"""Return the metadata JSON as the response body (top-level keys, not wrapped in `message`)."""
	origin, callback = _verify_https_site()
	frappe.local.response.update(registration.client_metadata(registration.cimd_client_id(origin), callback))
