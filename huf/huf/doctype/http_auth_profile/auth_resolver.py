# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Turn an HTTP Auth Profile into request material for one origin.

The profile's secret never leaves this module except as headers or a query
pair attached to a request whose origin matches ``base_url_origin``. Callers
get the plaintext values in ``ProfileAuth.secrets`` so they can redact them.
"""

import base64
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import frappe
from frappe import _

from huf.ai.outbound.ssrf import extract_origin

REDACTED = "[redacted]"


@dataclass(frozen=True)
class ProfileAuth:
	origin: tuple
	headers: dict = field(default_factory=dict)
	query: dict = field(default_factory=dict)
	secrets: tuple = ()

	def applies_to(self, url):
		"""True only when ``url`` has the same (scheme, host, port) as the profile origin."""
		try:
			return extract_origin(url) == self.origin
		except (TypeError, ValueError):
			return False

	def append_query(self, url):
		"""Return ``url`` with the profile's query pair appended (never stored, never logged)."""
		if not self.query:
			return url
		parts = urlsplit(url)
		pairs = parse_qsl(parts.query, keep_blank_values=True) + list(self.query.items())
		return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), parts.fragment))


def redact(text, secrets):
	"""Replace every known secret value (plain or URL-encoded) in ``text``."""
	if not text:
		return text
	out = str(text)
	for value in sorted({s for s in secrets if s}, key=len, reverse=True):
		out = out.replace(value, REDACTED)
	return out


def profile_allowed_for(profile_doc, user):
	"""Roles in ``allowed_roles`` may use the profile; an empty list means System Manager only."""
	roles = set(frappe.get_roles(user))
	allowed = {row.role for row in (profile_doc.allowed_roles or []) if row.role}
	if not allowed:
		return "System Manager" in roles
	return bool(roles & allowed)


def build_profile_auth(profile_doc):
	"""Compile a loaded HTTP Auth Profile into headers/query/secrets. Pure apart from password reads."""
	scheme = profile_doc.scheme
	secret = profile_doc.get_password("secret", raise_exception=False) or ""
	headers = {}
	query = {}
	secrets = []

	for row in profile_doc.extra_headers or []:
		value = row.get_password("value", raise_exception=False) or row.value or ""
		if row.key and value:
			headers[row.key] = value
			secrets.append(value)

	if scheme != "Custom Headers":
		if not secret:
			raise frappe.ValidationError(_("HTTP Auth Profile {0} has no secret").format(profile_doc.name))
		secrets.append(secret)
		if scheme == "API Key Header":
			headers[profile_doc.header_name] = secret
		elif scheme == "API Key Query":
			query[profile_doc.query_param_name] = secret
		elif scheme == "Bearer":
			headers["Authorization"] = f"Bearer {secret}"
		elif scheme == "Basic":
			token = base64.b64encode(f"{profile_doc.username}:{secret}".encode()).decode()
			headers["Authorization"] = f"Basic {token}"
			secrets.append(token)

	secrets.extend(quote_plus(s) for s in list(secrets))
	return ProfileAuth(
		origin=extract_origin(profile_doc.base_url_origin),
		headers=headers,
		query=query,
		secrets=tuple(dict.fromkeys(secrets)),
	)


def resolve_profile_auth(profile_name, user):
	"""Load the profile for ``user``. Raises PermissionError if the user may not use it."""
	profile_doc = frappe.get_doc("HTTP Auth Profile", profile_name)
	if not profile_allowed_for(profile_doc, user):
		raise frappe.PermissionError(
			_("You are not allowed to use HTTP Auth Profile {0}").format(profile_name)
		)
	return build_profile_auth(profile_doc)
