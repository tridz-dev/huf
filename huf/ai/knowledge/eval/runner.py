"""Retrieval evaluation runner: replays a dataset through the real search path.

Standalone and DocType-free: returns a JSON-serialisable report. Persistence and
answer-correctness grading belong to Track 04 and plug in through ``ReportSink``.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any, Protocol
from unittest.mock import patch

import frappe

from . import metrics
from .dataset import EvalCase, load_jsonl, parse_case

SCHEMA_VERSION = 1
DEFAULT_K = 5


class ReportSink(Protocol):
	"""Adapter interface for Track 04 (T04-PRe) persistence."""

	def save(self, report: dict) -> Any: ...


def _matches(item: dict, case: EvalCase) -> frozenset:
	"""Indexes of the case's expectations satisfied by one result."""
	meta = item.get("metadata") or {}
	idents = {
		str(v).strip()
		for v in (
			meta.get("input_id"),
			meta.get("source_title"),
			meta.get("file_name"),
			item.get("title"),
			item.get("input_id"),
		)
		if v
	}
	text = item.get("text") or ""
	out = set()
	for i, exp in enumerate(case.expected_inputs):
		if exp.strip() in idents:
			out.add(i)
	base = len(case.expected_inputs)
	for j, pat in enumerate(case.expected_passages):
		ok = bool(re.search(pat[3:], text)) if pat.startswith("re:") else pat.lower() in text.lower()
		if ok:
			out.add(base + j)
	return frozenset(out)


@contextmanager
def _as_user(user: str | None, allow: bool):
	if not user:
		yield
		return
	if not (frappe.flags.in_test or allow):
		frappe.throw("as_user is only allowed in tests (or with config allow_as_user=True)")
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous)


@contextmanager
def _rerank_override(rerank: bool | None, candidates: int | None):
	"""Force rerank on/off for a variant; ``None`` keeps the source/agent configuration."""
	if rerank is None and candidates is None:
		yield
		return
	from huf.ai.knowledge import retriever

	original = retriever._resolve_rerank

	def patched(sources, agent_name):
		cfg = original(sources, agent_name)
		if rerank is False:
			cfg.enabled = False
		elif rerank is True:
			cfg.enabled = True
		if candidates:
			cfg.candidates = candidates
		return cfg

	with patch.object(retriever, "_resolve_rerank", patched):
		yield


def _search(case: EvalCase, sources: list[str], cfg: dict) -> dict:
	from huf.ai.knowledge.retriever import knowledge_search_detailed

	with (
		_as_user(case.as_user, cfg.get("allow_as_user", False)),
		_rerank_override(cfg.get("rerank"), cfg.get("rerank_candidates")),
	):
		return knowledge_search_detailed(
			case.query,
			knowledge_sources=sources,
			top_k=int(cfg.get("top_k", DEFAULT_K)),
			filters=case.filters if case.filters is not None else cfg.get("filters"),
			min_score=cfg.get("min_score"),
			threshold_mode=cfg.get("threshold_mode"),
			agent_name=cfg.get("agent_name"),
		)


def run_retrieval_eval(
	dataset: list[EvalCase | dict],
	source: str | list[str],
	config: dict | None = None,
	clock: Callable[[], float] = time.perf_counter,
	search: Callable[[EvalCase, list[str], dict], dict] | None = None,
) -> dict:
	"""Run every case and return a report.

	``config`` keys: ``top_k`` (5), ``min_score``, ``threshold_mode``, ``filters``,
	``agent_name``, ``rerank`` (None keeps source config; True/False forces),
	``rerank_candidates``, ``allow_as_user``, ``label``.
	Same config + same corpus gives identical ``metrics``/``per_query`` (latency aside).
	"""
	cfg = dict(config or {})
	k = int(cfg.get("top_k", DEFAULT_K))
	sources = [source] if isinstance(source, str) else list(source)
	do_search = search or _search
	cases = [c if isinstance(c, EvalCase) else parse_case(c) for c in dataset]

	per_query, latencies, cost = [], [], 0.0
	pos_metrics: dict[str, list[float]] = {}
	neg_ok: list[float] = []
	denied_ok: list[float] = []
	for case in cases:
		start = clock()
		out = do_search(case, sources, cfg)
		latency_ms = (clock() - start) * 1000.0
		latencies.append(latency_ms)
		results = out.get("results") or []
		rerank = out.get("rerank") or {}
		q_cost = float(rerank.get("cost_estimate") or 0.0)
		cost += q_cost
		row = {
			"query": case.query,
			"result_count": len(results),
			"latency_ms": round(latency_ms, 3),
			"cost_estimate": q_cost,
			"rerank_applied": bool(rerank.get("applied")),
			"expect_denied": case.expect_denied,
			"expected_answer": case.expected_answer,
			"returned": [
				{"chunk_id": r.get("chunk_id"), "source": r.get("source"), "score": r.get("score")}
				for r in results
			],
		}
		if case.is_negative:
			ok = metrics.abstain_correct(len(results))
			row["abstain_correct"] = ok
			(denied_ok if case.expect_denied else neg_ok).append(ok)
		else:
			hits = [_matches(r, case) for r in results]
			row["metrics"] = metrics.case_metrics(hits, case.total_expected, k)
			for name, val in row["metrics"].items():
				pos_metrics.setdefault(name, []).append(val)
		per_query.append(row)

	agg = {name: round(metrics.mean(vals), 6) for name, vals in sorted(pos_metrics.items())}
	if neg_ok:
		agg["abstain_accuracy"] = metrics.mean(neg_ok)
	if denied_ok:
		agg["permission_accuracy"] = metrics.mean(denied_ok)
	return {
		"schema_version": SCHEMA_VERSION,
		"label": cfg.pop("label", None),
		"config": {k_: v for k_, v in cfg.items() if k_ != "allow_as_user"},
		"sources": sources,
		"k": k,
		"dataset_size": len(cases),
		"scored_cases": len(cases) - len(neg_ok) - len(denied_ok),
		"metrics": agg,
		"latency_ms": {
			"mean": round(metrics.mean(latencies), 3),
			"p50": round(metrics.percentile(latencies, 50), 3),
			"p95": round(metrics.percentile(latencies, 95), 3),
		},
		"cost_estimate": cost,
		"per_query": per_query,
	}


def compare_configs(dataset, source, configs: dict[str, dict], **kw) -> dict[str, dict]:
	"""A/B several config variants over the same dataset: ``{label: report}``."""
	return {
		label: run_retrieval_eval(dataset, source, {**cfg, "label": label}, **kw)
		for label, cfg in configs.items()
	}


def run_retrieval_eval_file(
	dataset_path: str,
	source: str,
	config: str | dict | None = None,
	output: str | None = None,
	sink: ReportSink | None = None,
) -> dict:
	"""``bench --site S execute huf.ai.knowledge.eval.runner.run_retrieval_eval_file --kwargs "{...}"``."""
	if isinstance(config, str):
		config = json.loads(config) if config.strip() else None
	report = run_retrieval_eval(
		load_jsonl(dataset_path), source.split(",") if "," in source else source, config
	)
	if output:
		with open(output, "w", encoding="utf-8") as fh:
			json.dump(report, fh, indent=2, sort_keys=True)
	if sink:
		sink.save(report)
	return report
