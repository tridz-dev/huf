"""Bench-less tests for Overview top missed queries and playground score_kind (B5/B6)."""

from unittest.mock import patch

from huf.ai.knowledge.insights import overview, playground


def _row(q, src, count, top):
	return {"query_text": q, "query_hash": q, "knowledge_source": src, "result_count": count, "top_score": top}


def test_punctuation_and_case_variants_group_and_list_sources():
	rows = [
		_row("refund timing?", "A", 0, None),
		_row("Refund  timing", "B", 0, None),
		_row("refund timing.", "C", 0, None),
	]
	out = overview.top_missed(rows, {"A": "faiss", "B": "chroma", "C": "sqlite_fts"})
	assert len(out) == 1 and out[0]["count"] == 3
	assert out[0]["sources"] == ["A", "B", "C"] and out[0]["top_score"] is None


def test_miss_uses_each_backends_own_floor():
	types = {"F": "faiss", "H": "sqlite_hybrid", "K": "sqlite_fts"}
	rows = [
		_row("q1", "F", 3, 0.54),  # below faiss floor 0.55: miss
		_row("q2", "F", 3, 0.56),  # fine
		_row("q3", "H", 3, 0.6),  # hybrid now reports vector similarity (sqlite_vec floor 0.53): fine
		_row("q4", "K", 2, 1.2),  # bm25, not a miss
	]
	out = overview.top_missed(rows, types)
	assert [m["query"] for m in out] == ["q1"] and out[0]["kind"] == "low_score"


def test_single_source_keeps_score_and_mixed_drops_it():
	types = {"F": "faiss", "C": "chroma"}
	one = overview.top_missed([_row("x", "F", 2, 0.3)], types)
	assert one[0]["top_score"] == 0.3 and one[0]["sources"] == ["F"]
	mixed = overview.top_missed([_row("x", "F", 2, 0.3), _row("x", "C", 2, 0.2)], types)
	assert mixed[0]["top_score"] is None and mixed[0]["sources"] == ["C", "F"]


def test_playground_per_source_carries_contract_fields():
	stats = {"per_source": [
		{"source": "F", "knowledge_type": "faiss", "skipped": None, "latency_ms": 1},
		{"source": "H", "knowledge_type": "sqlite_hybrid", "skipped": None, "latency_ms": 1},
		{"source": "K", "knowledge_type": "sqlite_fts", "skipped": None, "latency_ms": 1},
		{"source": "C", "knowledge_type": "chroma", "skipped": None, "latency_ms": 1},
	]}
	with patch.object(playground.frappe, "has_permission", return_value=True), patch.object(
		playground, "run_search", return_value={"results": [], "excluded": [], "stats": stats}
	), patch.object(playground, "get_search_diagnostics", return_value=[]):
		out = playground.playground_search("F", "q")
	by = {i["source"]: i for i in out["stats"]["per_source"]}
	assert by["F"]["score_kind"] == "distance_inverse" and by["F"]["suggested_min_score"] == 0.55
	assert by["H"]["score_kind"] == "distance_inverse" and by["H"]["suggested_min_score"] == 0.53
	assert by["K"]["score_kind"] == "bm25" and by["K"]["supported_modes"] == ["keyword"]
	assert by["C"]["score_kind"] == "cosine" and by["C"]["suggested_min_score"] == 0.45


def test_rates_and_missed_list_share_one_definition():
	types = {"F": "faiss", "K": "sqlite_fts"}
	rows = [
		_row("Refund Policy", "F", 0, None),
		_row("Late fees", "F", 2, 0.2),
		_row("kw", "K", 2, 0.1),  # bm25: no floor, not a miss
		_row("ok", "F", 2, 0.9),
	]
	s = overview.summarize(rows, types)
	missed = overview.top_missed(rows, types)
	assert (s["zero_result_rate"], s["low_score_rate"]) == (0.25, 0.25)
	assert sum(m["count"] for m in missed) == 2
	assert {m["query"] for m in missed} == {"Refund Policy", "Late fees"}


def test_logged_query_keeps_its_casing():
	from huf.ai.knowledge.insights.retrieval_log import display_query

	assert display_query("  Refund   Policy? ") == "Refund Policy?"
