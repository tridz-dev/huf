"""Who-am-I and escalation probe for a remote Frappe credential (T4.2).

The probe is read-only: it asks the remote site who the key belongs to, which roles that user has and what
permissions it holds on the designer-exclusion doctypes (see ``policy.DESIGNER_EXCLUSIONS``). It never
tries a write, so there is nothing to roll back. ``call_method`` is treated as a write by ``policy`` and is
not probed. The result decides the tier through ``policy.derive_tier``.
"""

from huf.ai.remote_site import policy


class ProbeError(Exception):
	"""A step of the probe failed; ``code`` is a stable key the UI maps to plain language."""

	def __init__(self, code, message):
		super().__init__(message)
		self.code = code


def probe_credential(client, extra_doctypes=()):
	"""Run the probe through ``client`` and return the snapshot plus derived tier.

	``client`` provides ``whoami() -> str``, ``roles() -> list[str]`` and ``permissions(doctype) -> dict``
	(ptype -> bool). A failing permission lookup is recorded as unknown (None) and fails closed in
	``derive_tier``. ``extra_doctypes`` are business doctypes (e.g. from discovery) used to tell the data
	tier from read-only. A failing whoami/roles lookup aborts: the credential stays unclassified.
	"""
	try:
		user = client.whoami()
		roles = list(client.roles())
	except ProbeError:
		raise
	except Exception as exc:
		raise ProbeError("whoami_failed", f"Could not identify the remote user: {exc}") from exc
	if not user or user == "Guest":
		raise ProbeError("whoami_failed", "The remote site did not accept this key (acting as Guest).")

	perms = {}
	for doctype in policy.DESIGNER_EXCLUSIONS + policy.DESIGNER_DOCTYPES + tuple(extra_doctypes):
		try:
			perms[doctype] = {p: bool(v) for p, v in (client.permissions(doctype) or {}).items()}
		except Exception:
			perms[doctype] = None  # unknown: counts as granted for the exclusion list

	snapshot = {"user": user, "roles": roles, "perms": perms, "complete": True}
	tier, escalation_capable, reasons = policy.derive_tier(snapshot)
	return {
		"remote_user": user,
		"remote_roles": roles,
		"tier": tier,
		"escalation_capable": escalation_capable,
		"reasons": reasons,
	}


class RemoteProbeClient:
	"""Production client: REST who-am-I plus MCP ``get_doctype_schema`` permissions, over the SSRF transport.

	``rest_get(path)`` and ``call_tool(name, args)`` are injected by the caller (see ``binding`` /
	``api``), so this class holds no network or secret handling of its own.
	"""

	def __init__(self, rest_get, call_tool):
		self._rest_get = rest_get
		self._call_tool = call_tool

	def whoami(self):
		return self._rest_get("/api/method/frappe.auth.get_logged_user").get("message")

	def roles(self):
		return self._rest_get("/api/method/frappe.core.doctype.user.user.get_roles").get("message") or []

	def permissions(self, doctype):
		result = self._call_tool("get_doctype_schema", {"doctype": doctype})
		mapped = policy.map_remote_error(result.get("error") if isinstance(result, dict) else None)
		if mapped:
			# A denial on get_doctype_schema means no access to the doctype: nothing is granted.
			return {}
		return (result or {}).get("permissions") or {}
