"""Secret references for config manifests: a credential is named, never written in the manifest.

Two forms are accepted wherever a kind takes a `secretRef`:

* `huf_<name>`: a key in the site config (set once by the operator). It can be used any number of times.
* `stash://<credentials_ref>[#field]`: a one-use stash made with `huf.ai.secrets.stash_secret` by the same
  user. The stash is consumed when the manifest is applied. With `#field` the reference names one value of a
  multi-value stash; without it a one-value stash is used as it is.

Plan output shows the placeholder `<from stash>`, never a value. Planning only inspects the stash; it never
consumes it. Applying consumes it inside the apply's savepoint, so a failed atomic apply gives the ref back.
A manifest whose resource was already applied from the same ref is `noop`, and the spent ref is not asked
for again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import frappe

from huf.api.v1.config.errors import SecretRefError
from huf.api.v1.errors import ValidationError

STASH_PREFIX = "stash://"
SITE_CONFIG_PREFIX = "huf_"
STASH_PLACEHOLDER = "<from stash>"
_STASH_RE = re.compile(r"^stash://([A-Za-z0-9][A-Za-z0-9_-]{0,139})(?:#([A-Za-z0-9_.-]{1,100}))?$")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


@dataclass(frozen=True)
class SecretRef:
	raw: str
	scheme: str  # "stash" | "site"
	ident: str  # stash name, or site-config key
	field: str | None = None

	@property
	def is_stash(self) -> bool:
		return self.scheme == "stash"

	@property
	def display(self) -> str:
		"""What a plan may show: the placeholder for a stash, the key name for site config."""
		return STASH_PLACEHOLDER if self.is_stash else self.ident


def parse(label: str, value, check_site_prefix: bool = True) -> SecretRef:
	"""Shape-check a `secretRef` string (no database access).

	`check_site_prefix=False` leaves the `huf_` rule for site-config keys to plan time, where it is a per-item error."""
	if not isinstance(value, str) or not value.strip():
		raise ValidationError(f"{label}: secretRef must be a non-empty string.")
	value = value.strip()
	if value.startswith(STASH_PREFIX):
		match = _STASH_RE.match(value)
		if not match:
			raise ValidationError(f"{label}: secretRef '{value}' must look like stash://<credentials_ref> or stash://<credentials_ref>#<field>.")
		return SecretRef(value, "stash", match.group(1), match.group(2))
	if _SCHEME_RE.match(value):
		raise ValidationError(f"{label}: secretRef scheme is not supported. Use stash://<credentials_ref> or a site-config key starting with '{SITE_CONFIG_PREFIX}'.")
	if check_site_prefix and not value.startswith(SITE_CONFIG_PREFIX):
		raise ValidationError(
			f"{label}: secretRef '{value}' must start with '{SITE_CONFIG_PREFIX}' (core site config keys "
			f"cannot be referenced) or be a stash:// reference."
		)
	return SecretRef(value, "site", value)


def _stash_state(label: str, ref: SecretRef) -> list[str]:
	from huf.ai.secrets import inspect_stash

	info = inspect_stash(ref.ident)
	problems = {
		"unknown": ("secret_ref_unknown", "was not found"),
		"forbidden": ("secret_ref_forbidden", "does not belong to you"),
		"consumed": ("secret_ref_consumed", "was already used; stash the secret again and send the new reference"),
		"expired": ("secret_ref_expired", "has expired; stash the secret again and send the new reference"),
	}
	if info["state"] in problems:
		code, why = problems[info["state"]]
		raise SecretRefError(f"{label}: secretRef '{ref.raw}' {why}.", code=code)
	return info["fields"]


def stash_fields(label: str, ref: SecretRef) -> list[str]:
	"""Plan time: the value names a stash holds (raises the coded error for a stash that cannot be used). Consumes nothing."""
	return _stash_state(label, ref)


def check_available(label: str, ref: SecretRef, multi: bool = False) -> None:
	"""Plan time: raise a coded error unless the reference can be resolved now. Consumes nothing.

	``multi`` is for a kind that takes every value of a stash (a credential set), so no ``#field`` is needed."""
	if not ref.is_stash:
		value = frappe.conf.get(ref.ident)
		if not value or not isinstance(value, str):
			raise ValidationError(f"{label}: secretRef '{ref.ident}' is not set in the site config.")
		return
	fields = _stash_state(label, ref)
	if ref.field and ref.field not in fields:
		raise SecretRefError(
			f"{label}: secretRef '{ref.raw}' names a field the stash does not hold. It holds: {', '.join(fields) or 'nothing'}.",
			code="secret_ref_field_missing",
		)
	if not ref.field and len(fields) > 1 and not multi:
		raise SecretRefError(
			f"{label}: secretRef '{ref.raw}' holds several fields ({', '.join(fields)}); name one with #<field>.",
			code="secret_ref_field_required",
		)


def resolve_values(label: str, ref: SecretRef, multi: bool = False) -> dict[str, str]:
	"""Apply time: every value the reference stands for. A stash is consumed here, exactly once.

	``multi`` takes the whole stash without a ``#field`` (a credential set), as in :func:`check_available`."""
	if not ref.is_stash:
		check_available(label, ref)
		return {ref.ident: frappe.conf.get(ref.ident)}
	check_available(label, ref, multi)
	from huf.ai.secrets import resolve_and_consume

	return resolve_and_consume(ref.ident)


def resolve_value(label: str, ref: SecretRef) -> str:
	"""Apply time: the single secret string the reference stands for."""
	values = resolve_values(label, ref)
	if ref.is_stash and ref.field:
		return values[ref.field]
	return next(iter(values.values()))
