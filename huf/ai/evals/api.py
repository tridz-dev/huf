"""Whitelisted evaluation APIs. All gated by the ``huf_evals_enabled`` flag."""

import frappe
from frappe import _

from huf.ai.evals import dataset_io
from huf.ai.evals.flags import require_evals_enabled
from huf.permissions import has_capability

_ALLOWED_EXT = {"csv": (".csv",), "json": (".json",)}


def _require(capability: str) -> None:
	require_evals_enabled()
	if not has_capability(frappe.session.user, capability):
		frappe.throw(_("You do not have the {0} capability.").format(capability), frappe.PermissionError)


def _read_file(file_url: str, fmt: str) -> str:
	file_doc = frappe.get_doc("File", {"file_url": file_url})
	frappe.has_permission("File", "read", file_doc, throw=True)
	name = (file_doc.file_name or "").lower()
	if not name.endswith(_ALLOWED_EXT[fmt]):
		frappe.throw(_("Expected a {0} file.").format(fmt.upper()))
	content = file_doc.get_content()
	if isinstance(content, str):
		content = content.encode("utf-8")
	if len(content) > dataset_io.MAX_BYTES:
		frappe.throw(_("File exceeds 5 MB limit"))
	return content.decode("utf-8-sig")


@frappe.whitelist(methods=["POST"])
def import_dataset(
	dataset: str,
	fmt: str = "json",
	content: str | None = None,
	file_url: str | None = None,
	mode: str = "upsert",
	dry_run: int | str | bool = 1,
) -> dict:
	"""Import cases from inline ``content`` or an uploaded ``file_url``. Dry-run by default."""
	_require("evals.write")
	fmt = (fmt or "").lower()
	if fmt not in dataset_io.FORMATS:
		frappe.throw(_("fmt must be csv or json"))
	if not content and not file_url:
		frappe.throw(_("Provide content or file_url"))
	if not content:
		content = _read_file(file_url, fmt)
	dry = frappe.parse_json(dry_run) if isinstance(dry_run, str) else dry_run
	return dataset_io.import_cases(dataset, content, fmt, mode, dry_run=bool(dry))


@frappe.whitelist()
def export_dataset(dataset: str, fmt: str = "json") -> str:
	_require("evals.read")
	return dataset_io.export_cases(dataset, (fmt or "").lower())


@frappe.whitelist()
def validate_case(case: str | dict) -> dict:
	"""Validate one case payload without saving it."""
	_require("evals.read")
	data = frappe.parse_json(case) if isinstance(case, str) else case
	if not isinstance(data, dict):
		frappe.throw(_("case must be an object"))
	errors = dataset_io.validate_case_dict(data)
	return {"valid": not errors, "errors": errors}


@frappe.whitelist(methods=["POST"])
def promote_to_case(
	source_doctype: str, source_name: str, dataset: str, include_tools: int | str = 1, redact: int | str = 1
) -> dict:
	"""Promote an Agent Message (assistant reply) or Agent Run Feedback (thumbs-down) into a case.

	Idempotent: promoting the same source into the same dataset returns the existing case.
	"""
	from huf.ai.evals import promote

	_require("evals.write")
	flag_tools = bool(frappe.parse_json(include_tools) if isinstance(include_tools, str) else include_tools)
	flag_redact = bool(frappe.parse_json(redact) if isinstance(redact, str) else redact)
	if source_doctype == "Agent Message":
		return promote.promote_message_to_case(
			source_name, dataset, include_tools=flag_tools, redact=flag_redact
		)
	if source_doctype == "Agent Run Feedback":
		return promote.promote_feedback_to_case(
			source_name, dataset, include_tools=flag_tools, redact=flag_redact
		)
	frappe.throw(_("source_doctype must be Agent Message or Agent Run Feedback"))
