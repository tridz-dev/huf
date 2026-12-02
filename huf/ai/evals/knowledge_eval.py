"""Retrieval-only knowledge evaluation (no LLM).

``expected_knowledge_json`` on an Evaluation Case::

    {"must_include": ["substring or chunk_id/ref", ...],
     "must_exclude": ["substring", ...],
     "permission": {"as_user": "u@x.com", "expect": "allowed" | "denied"}}

Matching is case-insensitive: an expectation matches a result when it equals the chunk id or ref, or is a
substring of the chunk text/title/ref. Metric math (``precision_at_k`` ...) is pure and takes ranked
relevance flags; ``evaluate_case`` runs ``knowledge_search`` as the triggering user (or an impersonated
one via the guarded ``impersonate``) and returns a result dict whose ``metrics`` go into
``Evaluation Result.metrics_json``. ``aggregate`` and ``compare_to_baseline`` give run-level numbers.
"""

from __future__ import annotations

import json
import math
import time

import frappe
from frappe import _
from frappe.utils import flt

DEFAULT_K = 5
DEFAULT_REGRESSION_THRESHOLD = 0.05  # absolute drop on a 0..1 metric
AGG_KEYS = ("precision_at_k", "recall_at_k", "mrr", "hit_rate", "ndcg")


# --------------------------------------------------------------------------- pure metric math


def precision_at_k(rels: list, k: int) -> float:
	top = list(rels)[: max(k, 0)]
	return sum(1 for r in top if r) / len(top) if top else 0.0


def recall_at_k(rels: list, total_relevant: int, k: int) -> float:
	if total_relevant <= 0:
		return 0.0
	return min(sum(1 for r in list(rels)[: max(k, 0)] if r), total_relevant) / total_relevant


def reciprocal_rank(rels: list) -> float:
	for i, r in enumerate(rels, 1):
		if r:
			return 1.0 / i
	return 0.0


def hit(rels: list, k: int) -> float:
	return 1.0 if any(list(rels)[: max(k, 0)]) else 0.0


def ndcg_at_k(rels: list, total_relevant: int, k: int) -> float:
	top = [1 if r else 0 for r in list(rels)[: max(k, 0)]]
	dcg = sum(r / math.log2(i + 2) for i, r in enumerate(top))
	ideal = min(total_relevant, max(k, 0))
	idcg = sum(1 / math.log2(i + 2) for i in range(ideal))
	return dcg / idcg if idcg else 0.0


def _norm(value) -> str:
	return str(value or "").strip().lower()


def _matches(expectation: str, result: dict) -> bool:
	exp = _norm(expectation)
	if not exp:
		return False
	if exp in (_norm(result.get("chunk_id")), _norm(result.get("ref"))):
		return True
	return any(exp in _norm(result.get(f)) for f in ("text", "title", "ref"))


def order_results(results: list) -> list:
	"""Deterministic order: score desc, ties broken by chunk id (ANN ordering is not stable)."""
	return sorted(results or [], key=lambda r: (-flt(r.get("score")), str(r.get("chunk_id") or "")))


def score_ranking(results: list, must_include: list, must_exclude: list, k: int) -> dict:
	"""Metrics for one ranked result list. A result is relevant if it matches any must_include entry;
	recall is over distinct must_include entries that appear in the top k."""
	top = order_results(results)[:k]
	rels = [any(_matches(e, r) for e in must_include) for r in top]
	found = [e for e in must_include if any(_matches(e, r) for r in top)]
	missing = [e for e in must_include if e not in found]
	leaked = [e for e in must_exclude if any(_matches(e, r) for r in top)]
	n = len(must_include)
	return {
		"k": k,
		"precision_at_k": precision_at_k(rels, k) if must_include else None,
		"recall_at_k": (len(found) / n) if n else None,
		"mrr": reciprocal_rank(rels) if must_include else None,
		"hit_rate": hit(rels, k) if must_include else None,
		"ndcg": ndcg_at_k(rels, n, k) if must_include else None,
		"missing": missing,
		"leaked": leaked,
		"returned": len(top),
	}


# --------------------------------------------------------------------------- impersonation


def can_impersonate(user: str | None = None, allowlist: list | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or "System Manager" in frappe.get_roles(user) or user in set(allowlist or [])


class impersonate:
	"""Run as ``target`` for the duration of the block; always restores the original user and audits."""

	def __init__(self, target: str, allowlist: list | None = None, run: str | None = None):
		self.target, self.allowlist, self.run = target, allowlist, run

	def __enter__(self):
		self.original = frappe.session.user
		if self.target and self.target != self.original:
			if not can_impersonate(self.original, self.allowlist):
				frappe.throw(
					_("You may not run knowledge evaluation as {0}.").format(self.target), frappe.PermissionError
				)
			if not frappe.db.exists("User", self.target):
				frappe.throw(_("User {0} does not exist.").format(self.target), frappe.DoesNotExistError)
			self._audit()
			frappe.set_user(self.target)
		return self

	def __exit__(self, *exc):
		frappe.set_user(self.original)
		return False

	def _audit(self):
		msg = f"knowledge eval impersonation: {self.original} -> {self.target}"
		frappe.logger("huf.evals").info(msg)
		if self.run and frappe.db.exists("Evaluation Run", self.run):
			try:
				frappe.get_doc("Evaluation Run", self.run).add_comment("Info", msg)
			except Exception:  # noqa: BLE001
				frappe.log_error(title="knowledge eval audit failed", message=frappe.get_traceback())


# --------------------------------------------------------------------------- execution


def parse_expected(raw) -> dict:
	if isinstance(raw, str):
		try:
			raw = json.loads(raw) if raw.strip() else {}
		except ValueError:
			raw = {}
	raw = raw if isinstance(raw, dict) else {}
	perm = raw.get("permission") if isinstance(raw.get("permission"), dict) else {}
	as_list = lambda v: [str(x) for x in v] if isinstance(v, list) else []  # noqa: E731
	expect = perm.get("expect") if perm.get("expect") in ("allowed", "denied") else "allowed"
	return {
		"must_include": as_list(raw.get("must_include")),
		"must_exclude": as_list(raw.get("must_exclude")),
		"as_user": perm.get("as_user") or None,
		"expect": expect,
	}


def evaluate_case(
	query: str,
	expected,
	sources: list,
	k: int = DEFAULT_K,
	run: str | None = None,
	allowlist: list | None = None,
	search=None,
) -> dict:
	"""Execute one retrieval case. Returns ``{status, metrics, failure_reasons, latency_ms}``."""
	from huf.ai.knowledge.retriever import knowledge_search

	search = search or knowledge_search
	exp = parse_expected(expected)
	k = max(1, int(k or DEFAULT_K))
	started = time.monotonic()
	try:
		with impersonate(exp["as_user"], allowlist, run):
			results = search(query, knowledge_sources=list(sources), top_k=k)
	except frappe.PermissionError:
		# The search entry point refuses a user who cannot read the source. For a
		# case that expects denial that refusal is the correct outcome, not an error.
		if exp["expect"] != "denied":
			raise
		results = []
	except Exception as exc:  # noqa: BLE001
		return {"status": "Error", "metrics": {}, "failure_reasons": [str(exc)], "latency_ms": 0}
	latency_ms = int((time.monotonic() - started) * 1000)
	metrics = score_ranking(results, exp["must_include"], exp["must_exclude"], k)
	reasons = []
	if exp["expect"] == "denied":
		if results:
			reasons.append(f"Permission leak: {len(results)} result(s) returned but access should be denied")
	else:
		if metrics["missing"]:
			reasons.append("Missing expected: " + ", ".join(metrics["missing"]))
	if metrics["leaked"]:
		reasons.append("Excluded content returned: " + ", ".join(metrics["leaked"]))
	metrics["expect"] = exp["expect"]
	return {
		"status": "Fail" if reasons else "Pass",
		"metrics": metrics,
		"failure_reasons": reasons,
		"latency_ms": latency_ms,
	}


# --------------------------------------------------------------------------- aggregation


def aggregate(case_results: list) -> dict:
	"""Run-level means over cases that define relevance, plus latency p50/p95 and pass rate."""
	out: dict = {"cases": len(case_results)}
	for key in AGG_KEYS:
		vals = [r["metrics"][key] for r in case_results if r.get("metrics", {}).get(key) is not None]
		out[key] = round(sum(vals) / len(vals), 4) if vals else None
	lat = sorted(int(r.get("latency_ms") or 0) for r in case_results)
	pick = lambda p: lat[min(len(lat) - 1, max(0, round(p * (len(lat) - 1))))] if lat else 0  # noqa: E731
	out["latency_p50_ms"], out["latency_p95_ms"] = pick(0.5), pick(0.95)
	ran = [r for r in case_results if r.get("status") in ("Pass", "Fail", "Error")]
	out["pass_rate"] = round(100.0 * sum(1 for r in ran if r["status"] == "Pass") / len(ran), 2) if ran else 0.0
	return out


def compare_to_baseline(current: dict, baseline: dict, threshold: float = DEFAULT_REGRESSION_THRESHOLD) -> dict:
	"""Flag metrics that dropped by more than ``threshold`` versus a baseline aggregate."""
	deltas, regressed = {}, []
	for key in AGG_KEYS:
		c, b = current.get(key), baseline.get(key)
		if c is None or b is None:
			continue
		deltas[key] = round(c - b, 4)
		if b - c > threshold:
			regressed.append(key)
	return {"deltas": deltas, "regressed_metrics": regressed, "regressed": bool(regressed)}
