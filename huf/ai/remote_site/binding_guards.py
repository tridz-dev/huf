"""Approval-resume fingerprint and unmanaged/managed MCP Server row guards (split from binding.py)."""

import frappe
from frappe import _

from huf.ai.remote_site import policy


# -- approved-write resume (RFS-082) -------------------------------------------------------------------


def current_binding_fingerprint(agent_doc, server_name):
	"""``(credential, fingerprint)`` of the agent's enabled binding for a managed server, or ``(None, None)``.

	Covers the credential's remote user, tier, revoked flag and a digest of its key and secret, plus the Remote
	Site's URL and enabled flag, so rotation or a re-probe to another identity voids a pending approval.
	"""
	from huf.ai.remote_site.binding import get_binding

	row = get_binding(agent_doc, server_name)
	if row is None:
		return None, None
	url = frappe.db.get_value("MCP Server", server_name, "server_url")
	cred = frappe.db.get_value(
		"Remote Credential", row.credential, ["site", "tier", "remote_user", "revoked"], as_dict=True
	)
	if not cred:
		return None, None
	site = frappe.db.get_value("Remote Site", cred.site, ["site_url", "enabled"], as_dict=True) or {}
	cred_doc = frappe.get_doc("Remote Credential", row.credential)
	digest = policy.secret_digest(cred_doc.get_password("api_key"), cred_doc.get_password("api_secret"))
	return row.credential, policy.binding_fingerprint(
		row.credential,
		f"{url}|{site.get('site_url') or ''}",
		row.tool_mode,
		row.require_write_approval,
		getattr(row, "allowed_doctypes", None),
		remote_user=cred.remote_user,
		tier=cred.tier,
		key_digest=digest,
		revoked=cred.revoked,
		site_enabled=site.get("enabled"),
		allow_code_reports=getattr(row, "allow_code_reports", 0),
	)


# -- unmanaged servers must not carry a non-bindable credential's key ---------------------------------


def _key_digests(api_key, api_secret):
	"""Keyed digests (policy.secret_digest) of the forms a key shows up in as an auth header value."""
	pair = f"{api_key}:{api_secret}"
	return {policy.secret_digest(v) for v in (pair, f"token {pair}", f"Bearer {pair}")}


def _header_digest(value):
	return policy.secret_digest((value or "").strip())


def _any_match(left, right):
	"""True when any digest in left equals one in right, compared in constant time."""
	import hmac

	found = False
	for a in left:
		for b in right:
			found |= hmac.compare_digest(a, b)
	return found


def _plain_secret(doc, fieldname):
	"""A Password field's value: the typed text on an unsaved edit, the stored secret once saved."""
	value = doc.get(fieldname)
	if value and set(value) != {"*"}:
		return value
	try:
		return doc.get_password(fieldname, raise_exception=False)
	except Exception:
		return None


def assert_no_non_bindable_key(server_doc):
	"""Refuse an unmanaged MCP Server whose auth header carries the key of a credential that may not be bound
	(builder, escalation-capable, unclassified or revoked). Compared by digest; nothing is printed."""
	if server_doc.get("managed_by_credential"):
		return
	values = [_plain_secret(server_doc, "auth_header_value")]
	values += [_plain_secret(row, "header_value") for row in (server_doc.get("custom_headers") or [])]
	digests = {_header_digest(v) for v in values if v}
	if not digests:
		return
	for row in frappe.get_all("Remote Credential", fields=["name", "tier", "escalation_capable", "revoked"]):
		if not policy.check_bindable(row.tier, row.escalation_capable, row.revoked):
			continue
		cred = frappe.get_doc("Remote Credential", row.name)
		key = cred.get_password("api_key", raise_exception=False)
		secret = cred.get_password("api_secret", raise_exception=False)
		if key and secret and _any_match(digests, _key_digests(key, secret)):
			frappe.throw(
				_("This server uses the key of a Remote Credential that cannot be used by agents."),
				title=_("Credential cannot be used by agents"),
			)


# -- a managed row is only ever written by the binding code ---------------------------------------------

MANAGED_LOCKED_FIELDS = (
	"managed_by_credential", "server_url", "transport_type", "auth_type", "auth_header_name", "auth_header_value",
)


def assert_managed_row_untouched(server_doc):
	"""Hand edits to a managed row's address or auth are refused, and its address must still be its site's root
	(``normalise_site_url``), so a stored key can never be sent to another host (RFS)."""
	if not server_doc.get("managed_by_credential") or server_doc.flags.from_binding:
		return
	before = None if server_doc.is_new() else server_doc.get_doc_before_save()
	changed = before is None or any(
		server_doc.has_value_changed(f) for f in MANAGED_LOCKED_FIELDS
	) or bool(server_doc.get("custom_headers")) != bool(before.get("custom_headers"))
	if changed:
		frappe.throw(
			_("This server is managed by a Remote Credential. Change the credential or site instead."),
			title=_("Managed server"),
		)
	_assert_url_matches_site(server_doc)


def _assert_url_matches_site(server_doc):
	from urllib.parse import urlparse

	site = frappe.db.get_value(
		"Remote Site", frappe.db.get_value("Remote Credential", server_doc.managed_by_credential, "site"), "site_url"
	)
	parsed = urlparse(server_doc.server_url or "")
	origin = f"{parsed.scheme}://{parsed.netloc}"
	root, error = policy.normalise_site_url(origin)
	if error or not site or root != site:
		frappe.throw(_("The address of a managed server must be its remote site."), title=_("Managed server"))
