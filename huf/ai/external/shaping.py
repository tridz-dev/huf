# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""What a published capability returns to the MCP client.

* With an output schema: the result is projected onto it at every depth. An object node with
  ``properties`` keeps only those keys (unless ``additionalProperties`` is ``true`` or a
  schema); arrays are projected item by item through ``items``. The projected result is then
  validated against the whole schema.
* Without an output schema: the target's result is returned unchanged except for fields that
  fail the cap: a value nested deeper than ``MAX_OUTPUT_DEPTH`` becomes ``"[omitted: too
  deep]"``, a string longer than ``MAX_FIELD_CHARS`` is cut and lists keep the first
  ``MAX_LIST_ITEMS`` items.
* Either way the serialized result is capped at ``MAX_OUTPUT_BYTES``.

Run failures never carry raw exception text: ``safe_error`` logs the detail server side and
returns a stable code with a short message.
"""

from __future__ import annotations

import json

import frappe

from huf.ai.external.capabilities import CapabilityError, _schemas

MAX_OUTPUT_BYTES = 64 * 1024
MAX_OUTPUT_DEPTH = 8
MAX_FIELD_CHARS = 16 * 1024
MAX_LIST_ITEMS = 500
MAX_ARGS_DEPTH = 32
TOO_DEEP = "[omitted: too deep]"
LOGGER = "huf.mcp_capabilities"


def depth_exceeds(value, limit: int) -> bool:
	"""True when ``value`` nests dicts/lists deeper than ``limit`` (iterative, no recursion)."""
	stack = [(value, 1)]
	while stack:
		node, depth = stack.pop()
		if isinstance(node, dict):
			children = node.values()
		elif isinstance(node, list):
			children = node
		else:
			continue
		if depth > limit:
			return True
		stack.extend((child, depth + 1) for child in children)
	return False


def cap_value(value, depth: int = 0):
	"""The value unchanged where it passes the depth/size caps; offending fields replaced."""
	if isinstance(value, dict | list) and depth >= MAX_OUTPUT_DEPTH:
		return TOO_DEEP
	if isinstance(value, dict):
		return {k: cap_value(v, depth + 1) for k, v in value.items()}
	if isinstance(value, list):
		return [cap_value(v, depth + 1) for v in value[:MAX_LIST_ITEMS]]
	if isinstance(value, str) and len(value) > MAX_FIELD_CHARS:
		return value[:MAX_FIELD_CHARS] + "…"
	return value


def project(value, schema, depth: int = 0):
	"""Drop fields the schema does not declare, at every depth."""
	if not isinstance(schema, dict):
		return cap_value(value, depth)
	if isinstance(value, dict | list) and depth >= MAX_OUTPUT_DEPTH:
		return TOO_DEEP
	if isinstance(value, dict):
		props = schema.get("properties")
		extra = schema.get("additionalProperties")
		if not isinstance(props, dict):
			return {k: project(v, extra, depth + 1) for k, v in value.items()} if extra is not False else {}
		out = {}
		for key, child in value.items():
			if key in props:
				out[key] = project(child, props[key], depth + 1)
			elif extra is True or isinstance(extra, dict):
				out[key] = project(child, extra if isinstance(extra, dict) else None, depth + 1)
		return out
	if isinstance(value, list):
		items = schema.get("items")
		return [project(v, items, depth + 1) for v in value[:MAX_LIST_ITEMS]]
	return cap_value(value, depth)


def shape_output(doc, output):
	"""Project ``output`` onto the published output schema (all depths), validate, cap size."""
	from jsonschema import Draft202012Validator

	_, output_schema = _schemas(doc)
	if output_schema:
		output = project(output, output_schema)
		if next(iter(Draft202012Validator(output_schema).iter_errors(output)), None) is not None:
			raise CapabilityError(
				"output_schema_mismatch", "The result did not match the published output schema."
			)
	else:
		output = cap_value(output)
	blob = json.dumps(output, default=str)
	if len(blob) > MAX_OUTPUT_BYTES:
		return {"truncated": True, "preview": blob[:MAX_OUTPUT_BYTES]}
	return output


def safe_error(kind: str, detail, run_id=None) -> dict | None:
	"""Stable error for a failed target run; the raw detail only goes to the server log."""
	if not detail:
		return None
	try:
		frappe.logger(LOGGER, allow_site=True).warning(
			json.dumps(
				{"event": "target_error", "kind": kind, "run_id": run_id, "detail": str(detail)[:2000]}
			)
		)
	except Exception:  # noqa: BLE001, S110 - logging must never change the outcome
		pass
	message = f"The {kind} run failed."
	if run_id:
		message += f" Ask an administrator to check run {run_id}."
	return {"code": f"{kind}_failed", "message": message}
