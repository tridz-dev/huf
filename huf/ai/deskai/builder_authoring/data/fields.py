"""Which DocTypes and fields may ever feed a public page.

A Builder data script reads records without permission checks, so these rules, run as the calling user when a page
is authored, are the security boundary.
"""

from __future__ import annotations

import re
from typing import Any

import frappe

TEXT_TYPES = frozenset({"Data", "Small Text", "Text", "Long Text", "Select", "Link", "Autocomplete", "Read Only"})
RICH_TYPES = frozenset({"Text Editor", "HTML Editor", "Markdown Editor"})
NUMBER_TYPES = frozenset({"Int", "Float", "Currency", "Percent"})
DATE_TYPES = frozenset({"Date", "Datetime"})
SCALAR_TYPES = TEXT_TYPES | NUMBER_TYPES | DATE_TYPES | {"Check", "Time"}
IMAGE_TYPES = frozenset({"Attach Image", "Attach"})
SHOWN_TYPES = SCALAR_TYPES | RICH_TYPES | IMAGE_TYPES
ROLE_TYPES = {
	"title": TEXT_TYPES | NUMBER_TYPES | DATE_TYPES,
	"meta": SCALAR_TYPES,
	"facts": SCALAR_TYPES,
	"summary": TEXT_TYPES | RICH_TYPES,
	"body": TEXT_TYPES | RICH_TYPES,
	"image": IMAGE_TYPES,
	"filter": SCALAR_TYPES,
	"order": SCALAR_TYPES,
	"key": frozenset({"Data"}),
}
STANDARD_FIELDS = {
	"name": ("ID", "Data"),
	"creation": ("Created On", "Datetime"),
	"modified": ("Last Updated On", "Datetime"),
	"docstatus": ("Document Status", "Int"),
}

# The framework's own DocTypes of these modules. A DocType made on the site may sit in any of them: the form
# builder files every one under "Custom". Those are customer data and are judged by name and fields only.
DENIED_MODULES = frozenset(
	{
		"Core", "Email", "Integrations", "Automation", "Desk", "Custom", "Workflow", "Printing", "Social",
		"Contacts", "System", "Build", "Data", "Users", "Flow", "Payroll", "Builder", "Studio", "Telephony", "Payment Gateways", "Payments", "Event Streaming",
	}
)  # fmt: skip
DENIED_DOCTYPES = frozenset(
	{
		"User", "File", "Communication", "Contact", "Address", "Employee", "Error Log", "Comment", "Version",
		"Journal Entry", "GL Entry", "Personal Data Download Request", "Personal Data Deletion Request",
		"Web Form", "Website Script", "Patient", "Job Applicant", "Expense Claim", "Employee Advance",
	}
)  # fmt: skip
DENIED_NAME = re.compile(r"\b(bank|salary|payroll|payslip|password|token|secret|credential|api key|oauth)s?\b", re.I)
DENIED_APP_NAME = re.compile(r"\b(payment|session|log)s?\b", re.I)  # only for DocTypes that ship with an app
SENSITIVE_FIELD = re.compile(
	r"passw|secret|token|api_?key|private_key|credential|(^|_)otp|salary|(^|_)ctc|(^|_)wage|bank|iban|swift|"
	r"account_(no|number)|card_(no|number)|(^|_)cvv|(^|_)pan(_|$)|passport|aadhaar|(^|_)ssn(_|$)|national_id|"
	r"tax_id|date_of_birth|(^|_)dob(_|$)|medical|diagnos|blood_group|religion|caste",
	re.I,
)
PERSONAL_FIELD = re.compile(r"e_?mail|phone|mobile|address|(^|_)gender|whatsapp", re.I)
PUBLISH_HINTS = (
	"published", "is_published", "publish", "show_in_website", "show_on_website", "published_in_website",
	"is_public", "public", "status", "enabled", "disabled",
)  # fmt: skip


def doctype_refusal(doctype: Any) -> tuple[str, str] | None:
	"""(code, message) when the calling user may not put this DocType on a public page."""
	if not isinstance(doctype, str) or not doctype.strip() or not frappe.db.exists("DocType", doctype):
		return "unknown_doctype", f"{doctype!r} is not a DocType on this site."
	# The same answer whether it is missing or unreadable would hide a fixable mistake; names are not secret here.
	if not frappe.has_permission(doctype, "read"):
		return "not_permitted", f"You cannot read {doctype}."
	meta = frappe.get_meta(doctype)
	if doctype in DENIED_DOCTYPES or DENIED_NAME.search(doctype) or (not meta.get("custom") and _is_system(doctype, meta)):
		return "sensitive_doctype", f"{doctype} holds private or system data and cannot feed a public page."
	if meta.get("issingle") or meta.get("istable") or meta.get("is_virtual"):
		return "unsupported_doctype", f"{doctype} is a settings, child or virtual DocType, not a list of records."
	return None


def _is_system(doctype: str, meta: Any) -> bool:
	module = str(meta.get("module") or "")
	return (
		module in DENIED_MODULES
		or module.split(" ")[0].lower() == "huf"
		or bool(DENIED_APP_NAME.search(doctype))
	)


def sees_every_record(doctype: str) -> bool:
	"""False when user permissions, owner rules or app hooks hide some records from the caller.

	The page would show those records to everybody, so such a caller must not author it.
	"""
	from frappe.desk.reportview import build_match_conditions

	try:
		return not build_match_conditions(doctype)
	except frappe.PermissionError:
		return False


def field_info(doctype: str, fieldname: str) -> dict[str, Any] | None:
	if fieldname in STANDARD_FIELDS:
		label, fieldtype = STANDARD_FIELDS[fieldname]
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype}
	for df in frappe.get_meta(doctype).fields:
		if df.get("fieldname") == fieldname:
			return df
	return None


def field_refusal(df: Any, role: str) -> tuple[str, str] | None:
	"""(code, message) when a field may not be used in this role on a public page."""
	name, fieldtype = df.get("fieldname"), df.get("fieldtype")
	if fieldtype == "Password" or SENSITIVE_FIELD.search(name or ""):
		return "sensitive_field", f"{name!r} holds private data and cannot be used on a public page."
	if int(df.get("permlevel") or 0) > 0 or df.get("mask"):
		return "restricted_field", f"{name!r} is restricted to some roles and cannot be used on a public page."
	if df.get("is_virtual"):
		return "unsupported_field", f"{name!r} is a virtual field."
	shown = role not in ("filter", "order")
	if shown and df.get("hidden"):
		return "restricted_field", f"{name!r} is hidden in the form, so it is not shown to the public either."
	if shown and fieldtype == "Link" and link_is_private(df.get("options")):
		return "sensitive_field", f"{name!r} would show {df.get('options')} IDs to the public."
	if fieldtype not in ROLE_TYPES[role]:
		return "wrong_field_type", f"{name!r} is a {fieldtype} field and cannot be used as {role}."
	return None


def link_is_private(doctype: Any) -> bool:
	return doctype in DENIED_DOCTYPES or bool(DENIED_NAME.search(str(doctype or "")))


def usable(doctype: str, role: str) -> list[str]:
	"""Fieldnames that field_refusal accepts for a role; used for the allowed list of an error."""
	names = [name for name, (_, kind) in STANDARD_FIELDS.items() if kind in ROLE_TYPES[role]]
	names = [name for name in names if role in ("filter", "order") or name == "name"]
	return names + [
		df.get("fieldname") for df in frappe.get_meta(doctype).fields if df.get("fieldname") and not field_refusal(df, role)
	]


def safe_fields(doctype: str) -> list[dict[str, Any]]:
	"""Compact field list for inspect(): only what a page may show or filter on."""
	out = []
	for df in frappe.get_meta(doctype).fields:
		kind = df.get("fieldtype")
		if kind not in SHOWN_TYPES:
			continue
		role = "image" if kind in IMAGE_TYPES else "summary" if kind in RICH_TYPES else "meta"
		if field_refusal(df, role):
			continue
		row = {"fieldname": df.get("fieldname"), "label": df.get("label") or df.get("fieldname"), "fieldtype": kind}
		if kind == "Select" and df.get("options"):
			row["options"] = [option for option in str(df.get("options")).split("\n") if option][:20]
		elif kind == "Link":
			row["options"] = df.get("options")
		if PERSONAL_FIELD.search(row["fieldname"]):
			row["personal"] = True
		out.append(row)
	return out


def publish_hints(doctype: str) -> list[str]:
	"""Fields that look like the switch between private and public records."""
	present = {df.get("fieldname"): df for df in frappe.get_meta(doctype).fields}
	return [name for name in PUBLISH_HINTS if name in present and not field_refusal(present[name], "filter")]


def readable_doctypes(query: str | None = None, limit: int = 20) -> list[str]:
	"""Names of the DocTypes this user could use as a source, best match first."""
	filters: dict[str, Any] = {"istable": 0, "issingle": 0}
	if query:
		filters["name"] = ["like", f"%{query}%"]
	shipped = {**filters, "custom": 0, "module": ["not in", sorted(DENIED_MODULES)]}
	names = frappe.get_all("DocType", filters={**filters, "custom": 1}, pluck="name", order_by="name asc", limit=300)
	names += frappe.get_all("DocType", filters=shipped, pluck="name", order_by="name asc", limit=300)
	out: list[str] = []
	for name in names:
		if len(out) >= limit:
			break
		if doctype_refusal(name) is None:
			out.append(name)
	return out
