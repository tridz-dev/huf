"""Remembers which Builder pages Huf wrote, and from what, without a schema change.

Like studio_authoring.plan_store, it keeps one keyed JSON row in the private "Huf Studio Action Spec" DocType
(System Manager only): ``app`` is the page name, ``app_creation`` the page's creation stamp and the action key is
``__builder_plan__:page``, which no Studio action ID can equal. Rows are written only after the Builder Page itself
was written with the caller's permissions.

A row holds ``{v, page, page_key, spec, spec_sha256, plan: {design, source, meta}, script_sha256, tree_sha256,
customized, sources, pending}``. ``script_sha256`` covers the page's own script; ``sources`` maps the namespace of each
source added later to ``{source, text}`` (see data.blocks). ``pending`` lists the namespaces the page will have after
its next publish, or is None when the stored script is already right: Builder keeps no draft of a data script, so a
served page waits for its approval here. A page Huf only added sources to has ``external: true`` and no spec. The page is ``huf`` while its tree is what Huf last wrote, ``customized`` once somebody else changed it
and ``external`` when Huf did not create it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.availability import PAGE
from huf.ai.deskai.builder_authoring.data import blocks
from huf.ai.deskai.studio_authoring.generic_actions import SPEC_DOCTYPE, _spec_name
from huf.ai.deskai.studio_authoring.plan_store import canonical, digest

ACTION = "__builder_plan__:page"
VERSION = 1
HUF, CUSTOMIZED, EXTERNAL = "huf", "customized", "external"


def make_record(page: str, plan: Mapping[str, Any], spec: Any, tree: Any, script: str) -> dict[str, Any]:
	return {
		"v": VERSION,
		"page": page,
		"page_key": plan["route"],
		"spec": spec,
		"spec_sha256": digest(spec),
		"plan": {key: plan[key] for key in ("archetype", "design", "source", "meta")},
		"script_sha256": digest(script or ""),
		"tree_sha256": digest(tree),
		"customized": False,
		"sources": {},
		"pending": None,
	}


def external_record(page: str) -> dict[str, Any]:
	"""For a page somebody built by hand, once Huf added a source to it. Its own script stays unknown to Huf."""
	return {
		"v": VERSION, "page": page, "page_key": page, "external": True, "spec": None, "spec_sha256": None,
		"plan": {"archetype": None, "design": None, "source": None, "meta": None}, "script_sha256": None,
		"tree_sha256": None, "customized": True, "sources": {}, "pending": None,
	}  # fmt: skip


def remember(record: Mapping[str, Any]) -> None:
	"""Insert or replace the page's row, in the caller's transaction."""
	page = record["page"]
	key = _spec_name(page, ACTION)
	if frappe.db.exists(SPEC_DOCTYPE, key):
		frappe.delete_doc(SPEC_DOCTYPE, key, ignore_permissions=True, force=True)
	frappe.get_doc(
		{
			"doctype": SPEC_DOCTYPE,
			"spec_key": key,
			"app": page,
			"action": ACTION,
			"app_creation": _created(page),
			"spec": canonical(record),
		}
	).insert(ignore_permissions=True)


def recall(page: str) -> dict[str, Any] | None:
	"""The stored record, or None when Huf did not create this page."""
	row = frappe.db.get_value(SPEC_DOCTYPE, _spec_name(page, ACTION), ["spec", "app_creation"], as_dict=True)
	if not row or row["app_creation"] != _created(page):
		return None
	record = json.loads(row["spec"])
	return record if record.get("v") == VERSION else None


def forget(page: str) -> None:
	key = _spec_name(page, ACTION)
	if frappe.db.exists(SPEC_DOCTYPE, key):
		frappe.delete_doc(SPEC_DOCTYPE, key, ignore_permissions=True, force=True)


def on_builder_page_trash(doc: Any, method: str | None = None) -> None:
	"""doc_events hook: the row goes with its page."""
	forget(doc.name)


def state(record: Mapping[str, Any] | None, tree: Any) -> str:
	if not record or record.get("external"):
		return EXTERNAL
	return HUF if not record["customized"] and digest(tree) == record["tree_sha256"] else CUSTOMIZED


def trusted_source(record: Mapping[str, Any] | None, script: str) -> dict[str, Any] | None:
	"""The source behind the page's own data script, only while that script is still the generated one."""
	own, _ = blocks.split(script or "")
	if not record or digest(own) != record["script_sha256"]:
		return None
	return record["plan"]["source"]


def added_sources(record: Mapping[str, Any] | None, script: str) -> dict[str, dict[str, Any]]:
	"""{namespace: source} of the added blocks in a script that are still as Huf wrote them."""
	known = (record or {}).get("sources") or {}
	_, texts = blocks.split(script or "")
	return {name: known[name]["source"] for name, text in texts.items() if name in known and known[name]["text"] == text}


def working_script(record: Mapping[str, Any] | None, script: str, tree: Any) -> str:
	"""The data script the page has after its next publish. Follows every change of the stored one."""
	if not record or record.get("pending") is None:
		return script or ""
	own, _ = blocks.split(script or "")
	return blocks.join(own, {name: record["sources"][name]["text"] for name in record["pending"] if blocks.used(name, tree)})


def with_sources(
	record: Mapping[str, Any], sources: Mapping[str, Any], stored: str, wanted: str
) -> dict[str, Any]:
	"""The record once the page should have ``wanted`` while its stored script is ``stored``."""
	_, now = blocks.split(stored)
	_, then = blocks.split(wanted)
	kept = {name: row for name, row in (record.get("sources") or {}).items() if name in now or name in then}
	for name, text in then.items():
		if name in sources:
			kept[name] = {"source": sources[name], "text": text}
	return {**record, "sources": kept, "pending": None if stored == wanted else list(then)}


def settle(page: str, script: str) -> None:
	"""The waiting script was published."""
	record = recall(page)
	if record:
		remember(with_sources(record, {}, script, script))


def after_patch(record: Mapping[str, Any] | None, before: Any, after: Any) -> dict[str, Any] | None:
	"""The record once Huf changed the tree. A page somebody else edited stays customized."""
	if not record:
		return None
	if record.get("external"):
		return dict(record)
	return {**record, "customized": state(record, before) != HUF, "tree_sha256": digest(after)}


def site_design() -> dict[str, Any] | None:
	return site_memory()["design"]


def site_memory() -> dict[str, Any]:
	"""Design, brand, links and legal line of the latest page Huf built that still exists, so new pages match it."""
	rows = frappe.get_all(
		SPEC_DOCTYPE,
		filters={"action": ACTION},
		fields=["app", "spec"],
		order_by="creation desc",
		limit=20,
		ignore_permissions=True,
	)
	for row in rows:
		if frappe.db.exists(PAGE, row["app"]):
			record = json.loads(row["spec"])
			if record.get("external"):
				continue
			content = record["spec"].get("content") if isinstance(record["spec"], dict) else None
			shared = {key: content[key] for key in ("brand", "links", "legal") if content.get(key)} if content else {}
			return {"design": record["plan"]["design"], **shared}
	return {"design": None}


def _created(page: str) -> str:
	return str(frappe.db.get_value(PAGE, page, "creation"))
