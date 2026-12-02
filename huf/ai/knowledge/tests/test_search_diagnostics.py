"""get_search_diagnostics wording for each source state."""

import unittest
from unittest.mock import patch

import frappe

from huf.ai.knowledge import retriever


class _Src(frappe._dict):
	pass


def _diag(src, permitted=True, errored=()):
	with (
		patch.object(retriever.frappe, "get_doc", return_value=src),
		patch.object(retriever.frappe, "has_permission", return_value=permitted),
	):
		return retriever.get_search_diagnostics(["S1"], errored=errored)[0]["reason"]


class TestSearchDiagnostics(unittest.TestCase):
	def test_ready_with_chunks_does_not_claim_empty(self):
		reason = _diag(_Src(status="Ready", disabled=0, total_chunks=12))
		self.assertIn("no passage matched", reason)
		self.assertIn("12", reason)
		self.assertNotIn("empty", reason)

	def test_ready_zero_chunks_says_empty(self):
		self.assertIn("empty", _diag(_Src(status="Ready", disabled=0, total_chunks=0)))
		self.assertIn("empty", _diag(_Src(status="Ready", disabled=0, total_chunks=None)))

	def test_not_ready(self):
		self.assertIn("status is Error", _diag(_Src(status="Error", disabled=0, total_chunks=5)))

	def test_disabled(self):
		self.assertIn("disabled", _diag(_Src(status="Ready", disabled=1, total_chunks=5)))

	def test_permission_before_chunk_count(self):
		reason = _diag(_Src(status="Ready", disabled=0, total_chunks=5), permitted=False)
		self.assertIn("permission denied", reason)
		self.assertNotIn("5", reason)

	def test_backend_error_not_reported_as_no_match(self):
		reason = _diag(_Src(status="Ready", disabled=0, total_chunks=5), errored={"S1"})
		self.assertIn("search failed", reason)
		self.assertNotIn("Traceback", reason)
