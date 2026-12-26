"""Attribution headers sent to the HUF Inference gateway (plan section 6.4)."""

from __future__ import annotations

import frappe

BRAND = "huf-inference"
MAX_LEN = 128
_MAX_DEPTH = 10

_FIELDS = (
	("run", "X-Huf-Run-Id"),
	("root_run", "X-Huf-Root-Run-Id"),
	("parent_run", "X-Huf-Parent-Run-Id"),
	("agent", "X-Huf-Agent"),
	("feature", "X-Huf-Feature"),
)


def build_attribution_headers(brand, run_ctx: dict | None, version: str | None = None) -> dict:
	"""Headers for one request; empty unless the provider brand is huf-inference."""
	if (brand or "").lower() != BRAND:
		return {}
	run_ctx = run_ctx or {}
	pairs = [(header, run_ctx.get(key)) for key, header in _FIELDS]
	pairs.append(("X-Huf-Installation-Version", version))
	return {h: str(v)[:MAX_LEN] for h, v in pairs if v not in (None, "")}


def resolve_run_context(context: dict | None, agent: str | None = None) -> dict:
	"""Run context from the LiteLLM call context: run, parent, root (top of the parent chain)."""
	run = (context or {}).get("agent_run_id")
	if not run:
		return {}
	parent = frappe.db.get_value("Agent Run", run, "parent_run") or None
	root, seen = run, {run}
	nxt = parent
	for _ in range(_MAX_DEPTH):
		if not nxt or nxt in seen:
			break
		root = nxt
		seen.add(nxt)
		nxt = frappe.db.get_value("Agent Run", nxt, "parent_run") or None
	return {
		"run": run,
		"root_run": root,
		"parent_run": parent,
		"agent": agent,
		"feature": (context or {}).get("feature") or "chat",
	}


def installation_version() -> str | None:
	try:
		return frappe.get_attr("huf.__version__")
	except Exception:
		return None
