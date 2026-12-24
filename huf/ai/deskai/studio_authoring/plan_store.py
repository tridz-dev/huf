"""Persist the approved plan with each Huf-authored Studio page, so the page can be re-derived and told apart from a hand-edited one.

Storage reuses the private "Huf Studio Action Spec" DocType (System Manager only, never in boot data, bound to the
app's creation stamp) with one row per page, action key ``__plan__:<page id>``. A new DocType and migration are not
needed: the row is a keyed JSON blob like the access and generic-action specs, it is deleted with the app by
``revoke_specs``, and the key cannot collide with an action ID because IDs cannot contain a colon.

Row JSON: ``{"v": 2, "page": <Studio Page name>, "page_id", "plan": <normalized v2 plan as compiled for that page>,
"params": <archetype params or null>, "plan_sha256", "blocks_sha256"}``.

``plan`` is the exact snapshot the page was compiled from (including the navigation entries it had then), so
``recompile`` reproduces ``draft_blocks`` byte for byte (canonical JSON) while Link title lookups and the theme are
unchanged. ``provenance`` is ``huf_plan`` when the page's current draft still hashes to ``blocks_sha256`` and
``customized`` otherwise (hand edits, or no plan stored): customized pages are never regenerated.

Version 1 rows hash the older block form: layout divs without ``originalElement``, and "main"/"nav" as the element
instead of ``attributes.role``. An untouched version 1 page keeps its provenance; ``regenerable`` converts its blocks
to the current form before comparing them with a recompile.

The helpers (hashing, recompile, provenance) need no database; only the storage functions touch Frappe.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

import frappe

PLAN_PREFIX = "__plan__:"
VERSION = 2
_VERSIONS = {1, VERSION}
_V1_ROLES = {"main": "main", "nav": "navigation"}
HUF_PLAN = "huf_plan"
CUSTOMIZED = "customized"


def canonical(value: Any) -> str:
	"""Canonical JSON: sorted keys, no whitespace. The only form that is hashed or compared."""
	return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value: Any) -> str:
	return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def make_record(page: str, page_id: str, plan: Mapping[str, Any], blocks: list[dict], params: Mapping[str, Any] | None = None) -> dict[str, Any]:
	"""The JSON stored for one page; `plan` must be the plan the blocks were compiled from."""
	return {
		"v": VERSION,
		"page": page,
		"page_id": page_id,
		"plan": json.loads(canonical(plan)),
		"params": None if params is None else json.loads(canonical(params)),
		"plan_sha256": digest(plan),
		"blocks_sha256": digest(blocks),
	}


def compile_page_blocks(plan: dict[str, Any], page_id: str) -> dict[str, Any]:
	"""Compile one page of a normalized plan: {blocks, resources, variables}. Same code path as draft creation."""
	from huf.ai.deskai.studio_authoring import layout

	page = next((p for p in plan["pages"] if p["id"] == page_id), None)
	if page is None:
		raise KeyError(page_id)
	blocks, resources, variables = layout._compile_page(plan, page)
	out = {"blocks": blocks, "resources": resources}
	if variables:
		out["variables"] = variables
	return out


def recompile(record: Mapping[str, Any]) -> list[dict]:
	"""Re-derive draft_blocks from the stored plan."""
	return compile_page_blocks(record["plan"], record["page_id"])["blocks"]


def provenance(record: Mapping[str, Any] | None, current_blocks: Any) -> str:
	"""huf_plan only when a plan is stored and the page's draft is exactly what that plan compiled to."""
	if not record or record.get("v") not in _VERSIONS:
		return CUSTOMIZED
	if isinstance(current_blocks, str):
		try:
			current_blocks = json.loads(current_blocks)
		except ValueError:
			return CUSTOMIZED
	return HUF_PLAN if digest(current_blocks) == record["blocks_sha256"] else CUSTOMIZED


def _from_v1(blocks: Any) -> list[dict]:
	"""Version 1 blocks in the current compiled form; the input is not changed."""
	from huf.ai.deskai.restore.studio_patch_rules import walk
	from huf.ai.deskai.studio_authoring.blocks._render import mark_containers

	blocks = json.loads(blocks if isinstance(blocks, str) else canonical(blocks))
	for block in walk(blocks):
		role = _V1_ROLES.get(block.get("originalElement"))
		if role:
			block["originalElement"], block["attributes"] = "div", {"role": role}
	return mark_containers(blocks)


def regenerable(record: Mapping[str, Any] | None, current_blocks: Any) -> bool:
	"""True when the page is untouched AND recompiling the stored plan still yields it (no drift)."""
	if provenance(record, current_blocks) != HUF_PLAN:
		return False
	try:
		expected = record["blocks_sha256"] if record["v"] == VERSION else digest(_from_v1(current_blocks))
		return digest(recompile(record)) == expected
	except Exception:  # noqa: BLE001 - a plan that no longer compiles is not regenerable
		return False


def _key(app: str, page_id: str) -> str:
	from huf.ai.deskai.studio_authoring.generic_actions import _spec_name

	return _spec_name(app, PLAN_PREFIX + page_id)


def store_page_plan(app: str, record: Mapping[str, Any]) -> None:
	"""Insert or replace the page's plan row, inside the approval transaction."""
	from huf.ai.deskai.studio_authoring.generic_actions import SPEC_DOCTYPE

	key = _key(app, record["page_id"])
	if frappe.db.exists(SPEC_DOCTYPE, key):
		frappe.delete_doc(SPEC_DOCTYPE, key, ignore_permissions=True, force=True)
	frappe.get_doc({
		"doctype": SPEC_DOCTYPE, "spec_key": key, "app": app, "action": PLAN_PREFIX + record["page_id"],
		"app_creation": str(frappe.db.get_value("Studio App", app, "creation")), "spec": canonical(record),
	}).insert(ignore_permissions=True)


def load_page_plan(app: str, page_id: str) -> dict[str, Any] | None:
	"""The stored record, or None when absent or the app was recreated under the same name."""
	from huf.ai.deskai.studio_authoring.generic_actions import SPEC_DOCTYPE

	created = frappe.db.get_value("Studio App", app, "creation")
	row = frappe.db.get_value(SPEC_DOCTYPE, _key(app, page_id), ["spec", "app_creation"], as_dict=True)
	if not row or created is None or str(created) != row["app_creation"]:
		return None
	return json.loads(row["spec"])


def load_for_studio_page(page_name: str) -> tuple[dict[str, Any] | None, str]:
	"""(record, provenance) for a Studio Page document name, from its live draft_blocks."""
	row = frappe.db.get_value("Studio Page", page_name, ["studio_app", "draft_blocks", "page_name"], as_dict=True)
	if not row:
		return None, CUSTOMIZED
	for record in _records(row["studio_app"]):
		if record["page"] == page_name:
			return record, provenance(record, row["draft_blocks"])
	return None, CUSTOMIZED


def _records(app: str) -> list[dict[str, Any]]:
	from huf.ai.deskai.studio_authoring.generic_actions import SPEC_DOCTYPE

	created = str(frappe.db.get_value("Studio App", app, "creation"))
	rows = frappe.get_all(SPEC_DOCTYPE, filters={"app": app, "action": ["like", PLAN_PREFIX + "%"], "app_creation": created}, pluck="spec", ignore_permissions=True)
	return [json.loads(spec) for spec in rows]
