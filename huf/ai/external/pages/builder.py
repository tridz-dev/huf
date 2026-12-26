# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Builder adapter: a thin caller of ``deskai.builder_authoring.service``, which owns every rule and permission."""

from __future__ import annotations

import difflib
from collections.abc import Mapping
from typing import Any

# What to do about a DocType that may not feed a public page.
_DOCTYPE_FIX = {
	"unknown_doctype": "Use one of allowed, or search with query.",
	"not_permitted": "Ask an administrator for a role that reads it.",
	"sensitive_doctype": "Use a DocType made for publishing, or write the content as sections.",
	"unsupported_doctype": "Use the DocType that holds these rows.",
}


def _service():
	# Imported on use: a site without Frappe Builder still serves the Studio surface.
	from huf.ai.deskai.builder_authoring import service

	return service


def unwrap(spec: Any) -> Any:
	if isinstance(spec, Mapping) and len(spec) == 1 and isinstance(spec.get("params"), Mapping):
		return dict(spec["params"])
	return spec


def catalog() -> dict[str, Any]:
	return _service().catalog()


def example(name: str) -> dict[str, Any] | None:
	"""``{name, when, spec}`` of one shipped example, or None."""
	from huf.ai.deskai.builder_authoring import examples

	return examples.get(name)


def example_names() -> list[str]:
	from huf.ai.deskai.builder_authoring import examples

	return list(examples.names())


def inspect(query: str | None = None, doctypes: list[str] | None = None, app: str | None = None) -> dict[str, Any]:
	result = _service().inspect(query=query, doctypes=doctypes)
	for item in result.get("doctypes") or []:
		error = item.get("error") if isinstance(item, Mapping) else None
		if error and "fix" not in error and error.get("code") in _DOCTYPE_FIX:
			error["fix"] = _DOCTYPE_FIX[error["code"]]
			if error["code"] == "unknown_doctype":
				names = _service().inspect().get("doctypes") or []
				error["allowed"] = difflib.get_close_matches(str(item["doctype"]), names, n=5, cutoff=0.5) or names
	return result


def validate(spec: Any) -> dict[str, Any]:
	result = _service().validate(unwrap(spec))
	if isinstance(result.get("outline"), str):  # one line per section is enough before the page exists
		lines = [line for line in result["outline"].splitlines() if not line.startswith(" ")]
		result = {**result, "outline": "\n".join(lines)}
	return {key: value for key, value in result.items() if value is not None}


def create(spec: Any) -> dict[str, Any]:
	return _service().create(unwrap(spec))


def read(page: str, block: str | None = None, depth: int | None = None) -> dict[str, Any]:
	return _service().read(page, block=block)


def patch(page: str, revision: str, ops: list, dry_run: bool = False) -> dict[str, Any]:
	return _service().patch(page, revision, ops, dry_run=dry_run)


def check(page: str) -> dict[str, Any]:
	return _service().check(page)


def publish_review(page: str, revision: str, **options: Any) -> dict[str, Any]:
	return _service().publish_review(page, revision, **options)


def publish(page: str, revision: str, digest: str, **options: Any) -> dict[str, Any]:
	return _service().publish(page, revision, digest, **options)
