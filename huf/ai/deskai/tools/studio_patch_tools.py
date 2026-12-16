"""Propose-only tool for allowlisted structural patches of an open Studio page draft."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.tools.propose_tools import _studio_target
from huf.ai.deskai.tools.session import ToolError, _proposal, _tool


@_tool(("ops",))
def deskai_propose_studio_patch(context, conversation_id, ops=None):
	"""Propose set_prop, set_style, set_text, set_filter, remove or insert ops on the open page draft. Never applies."""
	from huf.ai.deskai.restore import studio_patch_api as api

	if not isinstance(ops, list) or not ops:
		raise ToolError("ops must be a non-empty list; read the page first with deskai_read_studio_page")
	page, revision = _studio_target(context)
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_studio_patch",
		propose=api.propose_studio_patch,
		context=context,
		conversation_id=conversation_id,
		target=("Studio Page", page.name, revision),
		args={"app_name": page.studio_app, "ops": ops},
		artifact_kind="draft_diff",
		artifact_fields=lambda r: _fields(page.name, r),
	)


def _fields(page_name: str, review: dict[str, Any]) -> dict[str, Any]:
	rows = {f"Change {i}": _line(d) for i, d in enumerate(review["diff"][:30], start=1)}
	return {"target": {"doctype": "Studio Page", "docname": page_name}, "draft_only": True, **rows}


def _line(entry: dict[str, Any]) -> str:
	return f"{entry['op']} {entry['target']} {entry['path']}: {entry['before']!r} -> {entry['after']!r}"
