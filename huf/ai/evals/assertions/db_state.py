"""``db_state``: declarative read-only DB check, executed through the Frappe ORM with user permissions.

Never raw SQL, never ``get_all`` (which skips permissions). Runs as the triggering user. ``as_user`` is honoured
only for a System Manager or when the user is in the dataset's ``as_user_allowlist`` AND the triggering user may
write that User; impersonation is restored in ``finally`` and audited with a Comment on the impersonated User.
Doctypes can be restricted site-wide with the ``huf_eval_db_state_doctypes`` site-config list.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

from huf.ai.evals.assertions import AssertionResult, register

MAX_ROWS = 500
FORBIDDEN_USERS = ("Administrator", "Guest")


def _validate(spec):
	errs = []
	if not isinstance(spec.get("doctype"), str) or not spec.get("doctype"):
		errs.append("missing 'doctype'")
	if "filters" in spec and not isinstance(spec["filters"], (dict, list)):
		errs.append("'filters' must be an object or list")
	if "expect_fields" in spec and not isinstance(spec["expect_fields"], dict):
		errs.append("'expect_fields' must be an object")
	for k in ("expect_count", "expect_min_count", "expect_max_count"):
		if k in spec and (not isinstance(spec[k], int) or isinstance(spec[k], bool) or spec[k] < 0):
			errs.append(f"'{k}' must be a non-negative integer")
	if "as_user" in spec and not isinstance(spec["as_user"], str):
		errs.append("'as_user' must be a string")
	if not any(k in spec for k in ("expect_count", "expect_min_count", "expect_max_count", "expect_fields")):
		errs.append("needs one of expect_count, expect_min_count, expect_max_count, expect_fields")
	return errs


def can_impersonate(target: str, allowlist) -> bool:
	if not target or target in FORBIDDEN_USERS:
		return False
	if "System Manager" in frappe.get_roles():
		return True
	return target in (allowlist or []) and bool(frappe.has_permission("User", "write", target))


@contextmanager
def impersonate(target: str, allowlist=None):
	"""Switch the session user to ``target`` for the block, auditing it; always restores the original user."""
	if not can_impersonate(target, allowlist):
		raise frappe.PermissionError(f"Not allowed to run as {target}")  # noqa: TRY003
	original = frappe.session.user
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": "User",
			"reference_name": target,
			"content": f"Evaluation db_state assertion ran as {target}, requested by {original}",
		}
	).insert(ignore_permissions=True)
	frappe.set_user(target)
	try:
		yield
	finally:
		frappe.set_user(original)


def _check_doctype(doctype: str) -> None:
	allowed = frappe.conf.get("huf_eval_db_state_doctypes")
	if allowed and doctype not in allowed:
		raise frappe.PermissionError(f"{doctype} is not enabled for db_state assertions")  # noqa: TRY003
	if not frappe.db.exists("DocType", doctype):
		raise frappe.DoesNotExistError(f"Unknown doctype {doctype}")  # noqa: TRY003


def _query(spec: dict) -> list:
	doctype = spec["doctype"]
	_check_doctype(doctype)
	meta = frappe.get_meta(doctype)
	fields = ["name"]
	for f in spec.get("expect_fields") or {}:
		if not (meta.has_field(f) or f in ("owner", "creation", "modified", "docstatus", "name")):
			raise frappe.ValidationError(f"{doctype} has no field {f}")  # noqa: TRY003
		if f != "name":
			fields.append(f)
	return frappe.get_list(
		doctype,
		filters=spec.get("filters") or {},
		fields=fields,
		limit_page_length=MAX_ROWS + 1,
		order_by="name asc",
	)


@register("db_state", _validate)
def db_state(spec, obs):
	def run():
		return _query(spec)

	try:
		if spec.get("as_user"):
			with impersonate(spec["as_user"], obs.get("as_user_allowlist")):
				rows = run()
		else:
			rows = run()
	except frappe.PermissionError as exc:
		return AssertionResult("db_state", False, f"permission denied: {exc}")
	except (frappe.ValidationError, frappe.DoesNotExistError) as exc:
		return AssertionResult("db_state", False, str(exc))
	n = len(rows)
	if n > MAX_ROWS and set(spec) & {"expect_count", "expect_max_count", "expect_fields"}:
		return AssertionResult("db_state", False, f"more than {MAX_ROWS} rows matched; narrow the filters")
	if "expect_count" in spec and n != spec["expect_count"]:
		return AssertionResult("db_state", False, f"found {n} rows, expected {spec['expect_count']}")
	if "expect_min_count" in spec and n < spec["expect_min_count"]:
		return AssertionResult("db_state", False, f"found {n} rows, expected >= {spec['expect_min_count']}")
	if "expect_max_count" in spec and n > spec["expect_max_count"]:
		return AssertionResult("db_state", False, f"found {n} rows, expected <= {spec['expect_max_count']}")
	for field, want in (spec.get("expect_fields") or {}).items():
		if not rows or any(r.get(field) != want for r in rows):
			return AssertionResult("db_state", False, f"field {field} did not equal {want!r} on all rows")
	return AssertionResult("db_state", True, details={"rows": n})
