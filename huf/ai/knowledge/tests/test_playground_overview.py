# ruff: noqa: S101
"""Bench-less tests for the retrieval playground and Knowledge Overview helpers."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import retriever
from huf.ai.knowledge.backends import ChunkResult
from huf.ai.knowledge.insights import overview, playground
from huf.ai.knowledge.insights import retrieval_log as rl
from huf.ai.knowledge.library.reasons import friendly_reason


def test_query_hash_ignores_case_and_whitespace():
	assert rl.query_hash("  How  do I? ") == rl.query_hash("how do i?")
	assert rl.query_hash("a") != rl.query_hash("b")


def test_resolve_mode_reports_unavailable_instead_of_faking():
	assert rl.resolve_mode("sqlite_hybrid", "hybrid") == ("hybrid", None)
	assert rl.resolve_mode("sqlite_fts", "vector") == ("keyword", rl.NOT_AVAILABLE)
	assert rl.resolve_mode("weaviate", "hybrid") == (None, rl.NOT_AVAILABLE)
	assert rl.resolve_mode("sqlite_vec", None) == ("vector", None)


def _result(score, title="doc.md"):
	return ChunkResult(chunk_id=f"c{score}", text="x" * 40, title=title, score=score, metadata={})


def _fake_source(status="Ready", ktype="sqlite_hybrid", disabled=0):
	return MagicMock(status=status, knowledge_type=ktype, disabled=disabled)


def _run(results, **kw):
	backend = MagicMock()
	backend.search.return_value = results
	with (
		patch.object(retriever.frappe, "get_doc", return_value=_fake_source()),
		patch.object(retriever.frappe, "has_permission", return_value=True),
		patch.object(retriever, "get_backend", return_value=lambda: backend),
		patch.object(retriever, "_build_backend_config", return_value={}),
		patch.object(retriever, "_input_labels", return_value={}),
	):
		return retriever.run_search("q", ["KS"], **kw)


def test_run_search_drops_below_min_score_but_reports_them():
	out = _run([_result(0.9), _result(0.7), _result(0.4)], top_k=5, min_score=0.65)
	assert [r["score"] for r in out["results"]] == [0.9, 0.7]
	assert [r["score"] for r in out["excluded"]] == [0.4]
	assert out["stats"]["dropped_by_min_score"] == 1


def test_run_search_document_filter_and_per_source_threshold():
	out = _run(
		[_result(0.9, "stock.md"), _result(0.8, "buying.md")],
		top_k=5,
		document_filter="stock",
		min_score={"KS": 0.85},
	)
	assert [r["title"] for r in out["results"]] == ["stock.md"]
	assert out["stats"]["dropped_by_filter"] == 1


def test_document_filter_matches_input_label_not_just_chunk_title():
	r = ChunkResult(chunk_id="c", text="x", title="Pasted Text", score=0.9, metadata={"input_id": "KI-1"})
	assert retriever._matches_document_filter(r, "reorder", {"KI-1": "Reorder level guide.md"})
	assert not retriever._matches_document_filter(r, "valuation", {"KI-1": "Reorder level guide.md"})


def test_one_line_flattens_noisy_errors():
	assert (
		overview.one_line("\n*****\n  Resource 'x' not found.\n  Please download.")
		== "Resource 'x' not found. Please download."
	)
	assert len(overview.one_line("a" * 500)) == 160


def test_run_search_skips_not_ready_source():
	with patch.object(retriever.frappe, "get_doc", return_value=_fake_source(status="Error")):
		out = retriever.run_search("q", ["KS"])
	assert out["results"] == [] and out["stats"]["per_source"][0]["skipped"] == "not_ready"


def test_knowledge_search_logs_once_per_searched_source():
	with patch.object(retriever, "run_search") as rs, patch.object(retriever, "write_log") as wl:
		rs.return_value = {
			"results": [{"source": "KS", "score": 0.8}],
			"excluded": [{"source": "KS", "score": 0.2}],
			"stats": {
				"per_source": [
					{"source": "KS", "skipped": None, "latency_ms": 12},
					{"source": "X", "skipped": "not_ready", "latency_ms": 1},
				]
			},
		}
		out = retriever._knowledge_search(
			"hello", knowledge_sources=["KS", "X"], top_k=3, min_score=0.5, agent="Bot"
		)
	assert len(out) == 1
	wl.assert_called_once()
	kw = wl.call_args.kwargs
	assert (
		kw["source"] == "KS"
		and kw["result_count"] == 1
		and kw["top_score"] == 0.8
		and kw["below_threshold"] == 1
		and kw["agent"] == "Bot"
	)


def test_token_preview_cuts_at_budget():
	rows = [{"text": "a" * 400, "title": "t"}, {"text": "b" * 400, "title": "t"}]
	tp = playground.token_preview(rows, budget=150)
	assert tp["used"] == 100 and [s["included"] for s in tp["segments"]] == [True, False]


def test_parse_sources_keeps_primary_first_and_dedupes():
	assert playground.parse_sources("A", '["B","A"]') == ["A", "B"]
	assert playground.parse_sources("A", None) == ["A"]


def test_summarize_and_p95_and_missed():
	rows = [
		{
			"result_count": 3,
			"top_score": 0.9,
			"latency_ms": 100,
			"query_hash": "a",
			"query_text": "a",
			"knowledge_source": "KS",
		},
		{
			"result_count": 0,
			"top_score": None,
			"latency_ms": 300,
			"query_hash": "b",
			"query_text": "b",
			"knowledge_source": "KS",
		},
		{
			"result_count": 2,
			"top_score": 0.3,
			"latency_ms": 200,
			"query_hash": "c",
			"query_text": "c",
			"knowledge_source": "KS",
		},
		{
			"result_count": 0,
			"top_score": None,
			"latency_ms": 50,
			"query_hash": "b",
			"query_text": "b",
			"knowledge_source": "KS",
		},
	]
	types = {"KS": "faiss"}
	s = overview.summarize(rows, types)
	assert (
		s["searches"] == 4
		and s["zero_result_rate"] == 0.5
		and s["low_score_rate"] == 0.25
		and s["avg_top_score"] == 0.6
	)
	assert overview.summarize([])["searches"] == 0 and overview.summarize([])["avg_top_score"] is None
	missed = overview.top_missed(rows, types)
	assert missed[0]["query"] == "b" and missed[0]["count"] == 2 and missed[0]["top_score"] is None
	# Every listed miss is counted by the rates: 3 missed searches = 0.5 no-answer + 0.25 weak.
	assert sum(m["count"] for m in missed) == round((s["zero_result_rate"] + s["low_score_rate"]) * s["searches"])


@patch.object(overview, "_", new=lambda text, *a: text)
def test_compute_health_counts_and_problem_reasons():
	sources = [
		{"name": "A", "status": "Ready", "disabled": 0},
		{"name": "B", "status": "Error", "disabled": 0, "error_message": "Invalid API key"},
		{"name": "C", "status": "Indexing", "disabled": 0},
		{"name": "D", "status": "Ready", "disabled": 1},
		{"name": "E", "status": "Ready", "disabled": 0},
	]
	h = overview.compute_health(sources, {"E": {"count": 2, "error": "No text"}})
	assert (h["sources"], h["working"], h["not_working"], h["indexing"], h["paused"]) == (5, 1, 2, 1, 1)
	assert [p["source"] for p in h["problems"]] == ["B", "E"]
	assert h["problems"][0]["reason"] == "Invalid API key or credentials." and h["problems"][1]["pill"] == "Needs attention"


NLTK_RAW = (
	"Resource \x1b[93mstopwords\x1b[0m not found.\n  Please use the NLTK Downloader to obtain the resource:\n"
	"  >>> import nltk\n  >>> nltk.download('stopwords')"
)


@patch.object(overview, "_", new=lambda text, *a: text)
def test_compute_health_never_shows_raw_nltk_text():
	sources = [
		{"name": "B", "status": "Error", "disabled": 0, "error_message": NLTK_RAW},
		{"name": "E", "status": "Ready", "disabled": 0},
	]
	h = overview.compute_health(sources, {"E": {"count": 1, "error": NLTK_RAW}})
	assert h["problems"][0]["reason"] == friendly_reason(NLTK_RAW, source=True)
	for p in h["problems"]:
		assert "nltk" not in p["reason"].lower() and "Downloader" not in p["reason"]
	assert h["problems"][1]["reason"] == "This document could not be read."


def test_daily_series_covers_every_day_including_today():
	rows = [{"creation": "2026-12-01 10:00:00", "result_count": 1, "top_score": 0.8, "latency_ms": 5}]
	series = overview.daily_series(rows, "2026-11-25 00:00:00", 7)
	assert next(d["day"] for d in series) == "2026-11-25" and series[-1]["day"] == "2026-12-01"
	assert series[-1]["searches"] == 1 and series[0]["avg_top_score"] is None


def test_whitelisted_knowledge_search_cannot_forge_agent_or_skip_permissions():
	import inspect

	params = inspect.signature(retriever.knowledge_search).parameters
	assert not {"agent", "log", "ignore_permissions"} & set(params)
	with patch.object(retriever, "_knowledge_search", return_value=[]) as inner:
		retriever.knowledge_search("q", knowledge_source="KS")
	kw = inner.call_args.kwargs
	assert kw["agent"] is None and kw["ignore_permissions"] is False and kw["log"] is True


def test_whitelisted_knowledge_search_rejects_forged_kwargs():
	with unittest.TestCase().assertRaises(TypeError):
		retriever.knowledge_search(
			"q", knowledge_source="KS", agent="Victim", ignore_permissions=True, log=False
		)


def _agent_with_row(**row_vals):
	row = MagicMock(knowledge_source="KS", max_chunks=5, min_score=0.4, search_mode="Hybrid")
	for k, v in row_vals.items():
		setattr(row, k, v)
	doc = MagicMock()
	doc.get.return_value = [row]
	return doc, row


def test_apply_to_agent_partial_keeps_unspecified_fields():
	doc, row = _agent_with_row()
	with patch.object(playground.frappe, "get_doc", return_value=doc):
		out = playground.apply_to_agent("A", "KS", top_k=8)
	assert (row.max_chunks, row.min_score, row.search_mode) == (8, 0.4, "Hybrid")
	assert out["search_mode"] == "Hybrid" and doc.save.called


def test_apply_to_agent_empty_string_clears_explicitly():
	doc, row = _agent_with_row()
	with patch.object(playground.frappe, "get_doc", return_value=doc):
		playground.apply_to_agent("A", "KS", min_score="", mode="")
	assert (row.max_chunks, row.min_score, row.search_mode) == (5, 0, "")


@patch.object(overview, "_", new=lambda text, *a: text)
def test_unreadable_documents_use_singular_and_skip_repeated_generic_sentence():
	sources = [{"name": "E", "status": "Ready", "disabled": 0}]
	h = overview.compute_health(sources, {"E": {"count": 1, "error": "something odd"}})
	assert h["problems"][0]["reason"] == "This document could not be read."
	h = overview.compute_health(sources, {"E": {"count": 3, "error": "No text"}})
	assert h["problems"][0]["reason"].startswith("3 documents could not be read. No readable text")


@patch.object(overview, "_", new=lambda text, *a: text)
def test_source_error_explained_by_failed_documents_is_needs_attention():
	sources = [{"name": "B", "status": "Error", "disabled": 0, "error_message": "No text"}]
	h = overview.compute_health(sources, {"B": {"count": 2, "error": "No text"}})
	assert h["not_working"] == 1
	assert [p["pill"] for p in h["problems"]] == ["Needs attention"]


@patch.object(overview, "_", new=lambda text, *a: text)
def test_failed_web_pages_are_called_pages_everywhere():
	sources = [{"name": "E", "status": "Ready", "disabled": 0}]
	h = overview.compute_health(sources, {"E": {"count": 1, "error": "something odd", "pages": True}})
	assert h["problems"][0]["reason"] == "This page could not be read."
	h = overview.compute_health(sources, {"E": {"count": 2, "error": "No text", "pages": True}})
	assert h["problems"][0]["reason"] == "2 pages could not be read. No readable text was found in this page."
