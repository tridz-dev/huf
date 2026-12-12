"""Knowledge problems center: everything that blocks agents from answering, grouped by cause."""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime
from huf.ai.runtime.queues import KIND_KNOWLEDGE, enqueue_job

from huf.ai.knowledge.library.reasons import friendly_reason, item_reason

STALL_MINUTES = 30
PREVIEW_ROWS = 5
MAX_ROWS = 200
SCAN_LIMIT = 5000
ACTIVE = ("Pending", "Processing")


def _check_read() -> None:
	if not frappe.has_permission("Knowledge Source", "read"):
		frappe.throw(_("Not permitted to read knowledge sources"), frappe.PermissionError)


def _agents_by_source(sources: set[str]) -> dict[str, list[str]]:
	"""Agent names that attach each source (Agent Knowledge child rows)."""
	if not sources:
		return {}
	rows = frappe.get_all(
		"Agent Knowledge",
		filters={"parenttype": "Agent", "knowledge_source": ["in", list(sources)]},
		fields=["knowledge_source", "parent"],
		limit_page_length=SCAN_LIMIT,
	)
	names = {r["parent"] for r in rows}
	labels = (
		{
			a["name"]: a.get("agent_name") or a["name"]
			for a in frappe.get_all(
				"Agent",
				filters={"name": ["in", list(names)]},
				fields=["name", "agent_name"],
				limit_page_length=SCAN_LIMIT,
			)
		}
		if names
		else {}
	)
	out: dict[str, list[str]] = {}
	for r in rows:
		label = labels.get(r["parent"], r["parent"])
		if label not in out.setdefault(r["knowledge_source"], []):
			out[r["knowledge_source"]].append(label)
	return out


def _source_labels(names: set[str]) -> dict[str, str]:
	if not names:
		return {}
	rows = frappe.get_list(
		"Knowledge Source",
		filters={"name": ["in", list(names)]},
		fields=["name", "source_name"],
		limit_page_length=SCAN_LIMIT,
	)
	return {r["name"]: r["source_name"] or r["name"] for r in rows}


def _doc_label(r: dict) -> str:
	return r.get("file_name") or r.get("title") or r.get("url") or r["name"]


def _group(
	gid: str, kind: str, title: str, detail: str, rows: list[dict], unit: str, action: dict | None
) -> dict:
	return {
		"id": gid,
		"kind": kind,
		"title": title,
		"detail": detail,
		"unit": unit,
		"count": len(rows),
		"action": action,
		"rows": rows,
		"agents": sorted({a for r in rows for a in r["agents"]}),
	}


def _collect() -> list[dict]:
	"""All groups, full rows (callers trim). Reads respect the caller's permissions."""
	failed = frappe.get_list(
		"Knowledge Input",
		filters={"status": "Error"},
		fields=["name", "knowledge_source", "file_name", "title", "url", "error_message", "modified"],
		order_by="modified desc",
		limit_page_length=SCAN_LIMIT,
	)
	cutoff = add_to_date(now_datetime(), minutes=-STALL_MINUTES)
	stalled = frappe.get_list(
		"Knowledge Input",
		filters={"status": ["in", list(ACTIVE)], "modified": ["<", cutoff]},
		fields=["name", "knowledge_source", "file_name", "title", "url", "modified"],
		order_by="modified asc",
		limit_page_length=SCAN_LIMIT,
	)
	broken = frappe.get_list(
		"Knowledge Source",
		filters={"status": "Error", "disabled": 0},
		fields=["name", "source_name", "error_message", "modified"],
		order_by="modified desc",
		limit_page_length=SCAN_LIMIT,
	)
	failing = {r["knowledge_source"] for r in failed}
	# A source marked Error only because some documents failed is reported through those documents.
	broken = [b for b in broken if b["name"] not in failing]
	ids = {r["knowledge_source"] for r in failed + stalled} | {b["name"] for b in broken}
	agents = _agents_by_source(ids)
	labels = _source_labels(ids)

	def doc_row(r: dict, reason: str = "") -> dict:
		return {
			"id": r["name"],
			"document": _doc_label(r),
			"source": r["knowledge_source"],
			"source_label": labels.get(r["knowledge_source"], r["knowledge_source"]),
			"reason": reason,
			"agents": agents.get(r["knowledge_source"], []),
			"modified": str(r["modified"]),
		}

	groups: list[dict] = []
	by_reason: dict[str, list[dict]] = {}
	for r in failed:
		reason = item_reason(r.get("error_message"), r.get("url"), r.get("file_name"))
		by_reason.setdefault(reason, []).append(doc_row(r, reason))
	for reason, rows in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
		groups.append(
			_group(
				f"failed:{reason}",
				"failed",
				reason,
				_("These documents could not be read."),
				rows,
				"documents",
				{"type": "retry", "label": _("Retry these")},
			)
		)

	if stalled:
		rows = [doc_row(r, _("Waiting since {0}").format(r["modified"])) for r in stalled]
		groups.append(
			_group(
				"stalled",
				"stalled",
				_("Ingestion stalled: no worker picked up the job"),
				_("Queued for over {0} minutes. The background worker may be offline.").format(STALL_MINUTES),
				rows,
				"documents",
				{"type": "retry", "label": _("Requeue")},
			)
		)

	by_broken: dict[str, list[dict]] = {}
	for b in broken:
		reason = friendly_reason(b.get("error_message"), source=True)
		by_broken.setdefault(reason, []).append(
			{
				"id": b["name"],
				"document": "",
				"source": b["name"],
				"source_label": b["source_name"] or b["name"],
				"reason": reason,
				"agents": agents.get(b["name"], []),
				"modified": str(b["modified"]),
			}
		)
	for reason, rows in by_broken.items():
		groups.append(
			_group(
				f"source:{reason}",
				"source",
				reason,
				_("Searching and indexing both fail until this is fixed."),
				rows,
				"sources",
				{"type": "open", "label": _("Open source")},
			)
		)
	return groups


@frappe.whitelist()
def get_problems(expand: str = "") -> dict:
	"""Groups by cause, with a short row preview each (``expand`` returns one group's rows in full)."""
	_check_read()
	groups = _collect()
	failed_docs = sum(g["count"] for g in groups if g["kind"] == "failed")
	stalled = sum(g["count"] for g in groups if g["kind"] == "stalled")
	broken = sum(g["count"] for g in groups if g["kind"] == "source")
	agents = {a for g in groups for a in g["agents"]}
	for g in groups:
		g["rows"] = g["rows"][:MAX_ROWS] if g["id"] == expand else g["rows"][:PREVIEW_ROWS]
	return {
		"groups": groups,
		"totals": {
			"failed_documents": failed_docs,
			"stalled": stalled,
			"misconfigured": broken,
			"agents_affected": len(agents),
			"problems": failed_docs + stalled + broken,
		},
	}


@frappe.whitelist()
def get_problem_count() -> int:
	"""Sidebar badge: same total as get_problems (failed and stalled documents, plus sources not working for a reason no document explains)."""
	if not frappe.has_permission("Knowledge Source", "read"):
		return 0
	cutoff = add_to_date(now_datetime(), minutes=-STALL_MINUTES)
	failed_rows = frappe.get_list(
		"Knowledge Input",
		filters={"status": "Error"},
		fields=["knowledge_source"],
		limit_page_length=SCAN_LIMIT,
	)
	stalled = len(
		frappe.get_list(
			"Knowledge Input",
			filters={"status": ["in", list(ACTIVE)], "modified": ["<", cutoff]},
			pluck="name",
			limit_page_length=SCAN_LIMIT,
		)
	)
	broken_names = frappe.get_list(
		"Knowledge Source",
		filters={"status": "Error", "disabled": 0},
		pluck="name",
		limit_page_length=SCAN_LIMIT,
	)
	failing = {r["knowledge_source"] for r in failed_rows}
	broken = len([n for n in broken_names if n not in failing])
	return len(failed_rows) + stalled + broken


MAX_RETRY = 100


@frappe.whitelist(methods=["POST"])
def retry_problems(group: str = "", knowledge_source: str = "", confirm_all=0) -> dict:
	"""Retry failed or stalled documents of one group or source, or every one with ``confirm_all``.

	Needs write on each source. At most ``MAX_RETRY`` documents per request; ``remaining`` says how many were left.
	"""
	if not frappe.has_permission("Knowledge Input", "write"):
		frappe.throw(_("Not permitted to retry documents"), frappe.PermissionError)
	if not (group or knowledge_source or cint(confirm_all)):
		frappe.throw(_("Choose a group or knowledge source to retry, or confirm retrying everything"))
	from huf.ai.knowledge.bulk_api import retry_ingestion
	from huf.ai.knowledge.indexer import process_knowledge_input

	rows = [
		r
		for g in _collect()
		if g["kind"] in ("failed", "stalled") and (not group or g["id"] == group)
		for r in g["rows"]
		if not knowledge_source or r["source"] == knowledge_source
	]
	remaining = max(0, len(rows) - MAX_RETRY)
	rows = rows[:MAX_RETRY]
	retried, skipped = 0, []
	ingestions: dict[str, list[str]] = {}
	for r in rows:
		if not frappe.has_permission("Knowledge Source", "write", doc=r["source"]):
			skipped.append(r["id"])
			continue
		ing = frappe.db.get_value("Knowledge Input", r["id"], "ingestion")
		if ing:
			ingestions.setdefault(ing, []).append(r["id"])
			continue
		frappe.db.set_value(
			"Knowledge Input", r["id"], {"status": "Pending", "error_message": None, "attempts": 0}
		)
		enqueue_job(
			KIND_KNOWLEDGE,
			process_knowledge_input,
			legacy_queue="long",
			enqueue_after_commit=True,
			knowledge_input=r["id"],
		)
		retried += 1
	for ing, ids in ingestions.items():
		try:
			retry_ingestion(ing, only_failed=1)
			retried += len(ids)
		except Exception:  # noqa: BLE001 - one busy ingestion must not stop the rest
			frappe.clear_last_message()
			skipped.extend(ids)
	frappe.db.commit()
	return {"retried": cint(retried), "skipped": len(skipped), "remaining": remaining}
