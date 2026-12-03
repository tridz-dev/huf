"""Retrieval evaluation: pure metrics, dataset loader, runner and regression gate (T02-PR14).

Dataset schema (JSONL, one object per line; shared with Track 04 evaluation datasets)::

	{"query": str,
	 "expected_inputs": [Knowledge Input name | file name | title, ...],   # optional
	 "expected_passages": ["substring" | "re:<regex>", ...],               # optional
	 "expected_answer": str,          # optional, carried through; graded by Track 04
	 "as_user": "user@example.com",   # optional, tests only (needs frappe.flags.in_test)
	 "expect_denied": bool,           # optional, case passes only if nothing is returned
	 "filters": {...}}                # optional, forwarded to knowledge_search

A case with no expectations and ``expect_denied`` false is an *abstain* case: the
corpus should hold no answer, so the case passes only if nothing is returned.
"""
