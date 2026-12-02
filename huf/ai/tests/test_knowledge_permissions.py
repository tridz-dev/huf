from unittest.mock import MagicMock

from huf.ai.knowledge import context_builder as cb
from huf.ai.tests.unit_support import SupportCase


def _fx_env(self):
	monkeypatch = self.monkeypatch
	calls = []
	allowed = set()
	fr = MagicMock()
	fr.has_permission.side_effect = lambda dt, ptype, name: name in allowed
	monkeypatch.setattr(cb, "frappe", fr)
	monkeypatch.setattr(
		cb,
		"get_mandatory_knowledge",
		lambda agent: [{"knowledge_source": n, "max_chunks": 3} for n in ("KS-A", "KS-B")],
	)

	def search(query, knowledge_source, top_k, ignore_permissions=False, agent_name=None):
		calls.append((knowledge_source, ignore_permissions))
		return [{"text": f"secret-{knowledge_source}", "title": "t", "score": 1.0, "chunk_id": "1",
			"source": knowledge_source, "metadata": {}}]

	monkeypatch.setattr(cb, "knowledge_search", search)
	return allowed, calls, fr


class TestModule(SupportCase):
	def test_denied_source_not_injected(self):
		env = self.use(_fx_env)
		allowed, calls, _ = env
		r = cb.build_knowledge_context("ag", "q")
		assert r["context_text"] == "" and r["sources_used"] == []
		assert calls == []

	def test_allowed_source_injected(self):
		env = self.use(_fx_env)
		allowed, calls, _ = env
		allowed.add("KS-A")
		r = cb.build_knowledge_context("ag", "q")
		assert r["sources_used"] == ["KS-A"]
		assert "secret-KS-A" in r["context_text"] and "secret-KS-B" not in r["context_text"]

	def test_permitted_user_regression_all_sources(self):
		env = self.use(_fx_env)
		allowed, calls, _ = env
		allowed.update({"KS-A", "KS-B"})
		r = cb.build_knowledge_context("ag", "q")
		assert r["sources_used"] == ["KS-A", "KS-B"]
		assert "secret-KS-A" in r["context_text"] and "secret-KS-B" in r["context_text"]

	def test_never_ignores_permissions(self):
		env = self.use(_fx_env)
		allowed, calls, _ = env
		allowed.update({"KS-A", "KS-B"})
		cb.build_knowledge_context("ag", "q")
		assert calls and all(ign is False for _, ign in calls)

	def test_denial_log_has_no_content(self):
		env = self.use(_fx_env)
		_, _, fr = env
		cb.build_knowledge_context("ag", "q")
		msgs = [c.args[0] for c in fr.logger.return_value.debug.call_args_list]
		assert msgs and all("secret" not in m for m in msgs)


import importlib
from contextlib import contextmanager
from types import SimpleNamespace

import frappe as _frappe_mod

from huf.ai.knowledge import retriever as _retriever_module


def _load_undecorated_retriever():
	"""Reload retriever with an identity ``@frappe.whitelist`` so the test sees the plain function.

	Under the bench-less pytest stub ``frappe.whitelist()`` returns a mock, which would replace
	``knowledge_search`` with a mock object and hide the real permission logic.
	"""
	original = _frappe_mod.whitelist
	_frappe_mod.whitelist = lambda *a, **k: (lambda fn: fn)
	try:
		return importlib.reload(_retriever_module)
	finally:
		_frappe_mod.whitelist = original


rt = _load_undecorated_retriever()


def _search_env(self, allowed):
	monkeypatch = self.monkeypatch
	fr = MagicMock()
	fr.has_permission.side_effect = lambda dt, ptype, name: name in allowed
	fr.get_doc.side_effect = lambda dt, name: SimpleNamespace(
		status="Ready", disabled=0, knowledge_type="sqlite_fts"
	)
	fr.get_traceback.return_value = ""
	monkeypatch.setattr(rt, "frappe", fr)
	monkeypatch.setattr(rt, "_build_backend_config", lambda source: {})
	backend_calls = []

	class _Backend:
		def initialize(self, source_name, config):
			self.source_name = source_name

		def search(self, query, top_k=5, filters=None):
			backend_calls.append(self.source_name)
			return [SimpleNamespace(text=f"secret-{self.source_name}", title="t", score=1.0,
				chunk_id="1", metadata={}, ref=None)]

	monkeypatch.setattr(rt, "get_backend", lambda knowledge_type: _Backend)

	@contextmanager
	def _span(*args, **kwargs):
		yield MagicMock()

	import huf.ai.observability.spans as spans
	monkeypatch.setattr(spans, "recorded_span", _span)
	return fr, backend_calls


class TestWhitelistedSearchPermissions(SupportCase):
	def test_restricted_user_cannot_bypass_with_ignore_permissions(self):
		_, backend_calls = self.use(lambda s: _search_env(s, allowed=set()))
		out = rt.knowledge_search("q", knowledge_source="KS-A", ignore_permissions=True)
		assert out == []
		assert backend_calls == []

	def test_restricted_user_denied_without_param(self):
		_, backend_calls = self.use(lambda s: _search_env(s, allowed=set()))
		assert rt.knowledge_search("q", knowledge_source="KS-A") == []
		assert backend_calls == []

	def test_permitted_user_still_gets_results_with_param(self):
		_, backend_calls = self.use(lambda s: _search_env(s, allowed={"KS-A"}))
		out = rt.knowledge_search("q", knowledge_source="KS-A", ignore_permissions=True)
		assert [r["source"] for r in out] == ["KS-A"]
		assert backend_calls == ["KS-A"]

	def test_permitted_user_regression_multi_source_no_param(self):
		self.use(lambda s: _search_env(s, allowed={"KS-A", "KS-B"}))
		out = rt.knowledge_search("q", knowledge_sources=["KS-A", "KS-B"], top_k=5)
		assert sorted(r["source"] for r in out) == ["KS-A", "KS-B"]

	def test_ignore_permissions_param_logs_deprecation(self):
		fr, _ = self.use(lambda s: _search_env(s, allowed={"KS-A"}))
		rt.knowledge_search("q", knowledge_source="KS-A", ignore_permissions=True)
		fr.logger.return_value.warning.assert_called()

	def test_private_inner_search_has_no_bypass_parameter(self):
		import inspect
		assert "ignore_permissions" not in inspect.signature(rt._knowledge_search).parameters
