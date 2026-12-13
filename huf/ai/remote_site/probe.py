"""Who-am-I and escalation probe for a remote Frappe credential (T4.2).

The probe is read-only: it asks the remote site who the key belongs to, which roles that user has and what
permissions it holds on the designer-exclusion doctypes (see ``policy.DESIGNER_EXCLUSIONS``). It never
tries a write, so there is nothing to roll back. ``call_method`` is treated as a write by ``policy`` and is
not probed. The result decides the tier through ``policy.derive_tier``.
"""

import json
import ssl

import httpx

from huf.ai.remote_site import policy


class ProbeError(Exception):
	"""A step of the probe failed; ``code`` is a stable key the UI maps to plain language."""

	def __init__(self, code, message):
		super().__init__(message)
		self.code = code


_TLS_MESSAGE = "The remote site's security certificate could not be verified."
_TIMEOUT_MESSAGE = "The remote site took too long to answer."
_UNREACHABLE_MESSAGE = "Could not reach the remote site. Check the address and that it is running."


def _classify_transport_error(exc):
	"""``(code, message)`` for a transport failure; walks the cause chain. Messages are fixed text, never ``str(exc)``."""
	seen = set()
	while exc is not None and id(exc) not in seen:
		seen.add(id(exc))
		if isinstance(exc, ssl.SSLError):
			return "tls_error", _TLS_MESSAGE
		if isinstance(exc, httpx.TimeoutException | TimeoutError):
			return "timeout", _TIMEOUT_MESSAGE
		exc = exc.__cause__ or exc.__context__
	return "unreachable", _UNREACHABLE_MESSAGE


def probe_credential(client, extra_doctypes=()):
	"""Run the probe through ``client`` and return the snapshot plus derived tier.

	``client`` provides ``whoami() -> str``, ``roles() -> list[str]`` and ``permissions(doctype) -> dict``
	(ptype -> bool; ``{}`` only for an explicit remote denial, ``None`` when unknown). A failing permission lookup is recorded as unknown (None) and fails closed in
	``derive_tier``. ``extra_doctypes`` are business doctypes (e.g. from discovery) used to tell the data
	tier from read-only. A failing whoami/roles lookup aborts: the credential stays unclassified.
	"""
	try:
		user = client.whoami()
		roles = list(client.roles())
	except ProbeError:
		raise
	except Exception as exc:
		# Plain language only: the raw transport text names internal hosts and ports (RFS-068).
		raise ProbeError(*_classify_transport_error(exc)) from exc
	if not user or user == "Guest":
		raise ProbeError("whoami_failed", "The remote site did not accept this key (acting as Guest).")

	perms = {}
	doctypes = policy.DESIGNER_EXCLUSIONS + policy.DESIGNER_DOCTYPES + policy.BUSINESS_DOCTYPES + tuple(extra_doctypes)
	for doctype in dict.fromkeys(doctypes):
		try:
			granted = client.permissions(doctype)
		except ProbeError:
			raise  # MCP disabled / no MCP access: the whole probe is unclassified (RFS-066/069)
		except Exception:
			perms[doctype] = None  # unknown: counts as granted for the exclusion list
		else:
			if granted is None:
				perms[doctype] = None  # unparsed/missing permissions: unknown, fail closed
			else:
				perms[doctype] = {p: bool(v) for p, v in granted.items()}

	snapshot = {"user": user, "roles": roles, "perms": perms, "complete": True}
	tier, escalation_capable, reasons = policy.derive_tier(snapshot)
	return {
		"remote_user": user,
		"remote_roles": roles,
		"tier": tier,
		"escalation_capable": escalation_capable,
		"reasons": reasons,
		"readable_doctypes": _names_with(perms, ("read",)),
		"writable_doctypes": _names_with(perms, ("write", "create")),
	}


MAX_LISTED_DOCTYPES = 50


def _names_with(perms, ptypes):
	"""Doctype names (sorted, capped) for which the key holds any of ``ptypes``. Unknown (None) is not listed."""
	names = sorted(d for d, granted in perms.items() if granted and any(granted.get(p) for p in ptypes))
	return names[:MAX_LISTED_DOCTYPES]


class RemoteProbeClient:
	"""Production client: REST who-am-I plus MCP ``get_doctype_schema`` permissions, over the SSRF transport.

	``rest_get(path)`` and ``call_tool(name, args)`` are injected by the caller (see ``binding`` /
	``api``), so this class holds no network or secret handling of its own.
	"""

	def __init__(self, rest_get, call_tool):
		self._rest_get = rest_get
		self._call_tool = call_tool
		self._user = None

	def whoami(self):
		self._user = self._rest_get("/api/method/frappe.auth.get_logged_user").get("message")
		return self._user

	def roles(self):
		"""Roles of the logged user, read from its own User record (every user may read it; v16 has no get_roles)."""
		from urllib.parse import quote

		user = self._user or self.whoami()
		body = self._rest_get(f"/api/method/frappe.client.get?doctype=User&name={quote(user, safe='')}")
		doc = body.get("message") if isinstance(body, dict) else None
		if not isinstance(doc, dict) or not isinstance(doc.get("roles"), list):
			# An error body (exc_type, exception, ...) must not read as "no roles": that skips the escalation check.
			raise ProbeError("roles_failed", "The remote site did not return this user's roles.")
		return [r.get("role") for r in doc["roles"] if isinstance(r, dict) and r.get("role")]

	def permissions(self, doctype):
		"""ptype -> bool; ``{}`` for an explicit remote denial; ``None`` when the answer has no usable permissions."""
		result = self._call_tool("get_doctype_schema", {"doctype": doctype})
		text = _error_text(result)
		mapped = policy.map_remote_error(text)
		if mapped:
			if mapped["error_code"] == "remote_mcp_access":
				raise ProbeError("no_mcp_access", "The remote user has no role that allows MCP access.")
			# A denial on get_doctype_schema means no access to the doctype: nothing is granted.
			return {}
		if isinstance(result, dict) and result.get("success") is False and result.get("error"):
			# Transport-level failure (not a remote denial): the MCP endpoint is missing or broken.
			raise ProbeError(*_classify_mcp_failure(str(result["error"])))
		return _extract_permissions(result)


def _extract_permissions(result):
	"""Find the ``permissions`` dict in a schema result, also inside an MCP text content block."""
	if not isinstance(result, dict):
		return None
	perms = result.get("permissions")
	if isinstance(perms, dict):
		return perms
	for block in result.get("content") or []:
		text = block.get("text") if isinstance(block, dict) else None
		if not text:
			continue
		try:
			parsed = json.loads(text)
		except (TypeError, ValueError):
			continue
		if isinstance(parsed, dict) and isinstance(parsed.get("permissions"), dict):
			return parsed["permissions"]
	return None


def _error_text(result):
	"""Error text of a tool result: the ``error`` key, or the text blocks of an ``isError`` MCP result."""
	if not isinstance(result, dict):
		return None
	if result.get("error"):
		return str(result["error"])
	if result.get("isError"):
		return " ".join(
			str(b.get("text")) for b in result.get("content") or [] if isinstance(b, dict) and b.get("text")
		)
	return None


def _classify_mcp_failure(text):
	"""``(code, message)`` for a failed MCP call: an HTML 404 or missing endpoint means MCP is disabled."""
	lowered = text.lower()
	if "certificate" in lowered or "ssl" in lowered or "tls" in lowered:
		return "tls_error", _TLS_MESSAGE
	if "timed out" in lowered or "timeout" in lowered:
		return "timeout", _TIMEOUT_MESSAGE
	if "404" in lowered or "not found" in lowered or "<html" in lowered or "<!doctype" in lowered or "json" in lowered:
		return "mcp_disabled", "MCP is not enabled on the remote site. Turn it on in the remote site's settings."
	if "401" in lowered or "403" in lowered or "unauthorized" in lowered or "forbidden" in lowered:
		return "bad_key", "The remote site rejected this key."
	return "mcp_failed", "The remote site's MCP endpoint did not answer correctly."
