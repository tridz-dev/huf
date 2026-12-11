# ruff: noqa: S101, S105, S310, S603, TRY003, RUF012, B007
"""Glue that runs the real deployment loader -> registry -> backend -> transport path.

Only the edges are replaced: the DB row query (``_load_model_context``), ``frappe.get_doc`` for
AI Provider documents, ``frappe.throw`` (so ``validate_api_base_url`` raises without a site) and
the loggers (so tests can assert on what was logged). Deployments are built purely from
catalog entries, never from vendor-specific code.
"""

from __future__ import annotations

import json
import time
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.decision import catalog
from huf.ai.decision.ops import deployment_loader
from huf.ai.decision.runtime import DecisionRuntime
from huf.ai.decision.types import (
	CandidateSource,
	DecisionPolicy,
	DecisionRequest,
	Option,
	Question,
	QuestionKind,
	StateBinding,
)

SECRET = "sk-mock-9f3a1c-do-not-log"
MODEL_KEY = "mock-decision-model"

#: Catalog keys for the vendor styles the contract tests cover (data only).
STYLES = {
	"jev": "typesafe/jev-latest",
	"clef": "cloudflare/clef",
	"clef-flash": "cloudflare/clef-flash",
	"gpt-6-luna": "openai/gpt-6-luna",
	"perplexity": "perplexity/pplx-decider-v1-27b",
}


class _AttrDict(dict):
	__getattr__ = dict.get


class LogRecorder:
	def __init__(self):
		self.lines: list[str] = []

	def _add(self, *args, **kwargs):
		self.lines.append(" ".join(str(part) for part in (*args, *kwargs.values())))

	debug = info = warning = error = exception = critical = _add


def provider_doc(name="Mock Provider", *, api_key=SECRET, api_base_url=None, is_local=False, brand="other", timeout_seconds=30):
	return SimpleNamespace(
		name=name,
		provider_brand=brand,
		api_base_url=api_base_url,
		is_local_llm=is_local,
		timeout_seconds=timeout_seconds,
		get_password=lambda field, raise_exception=False: api_key,
	)


def row_from_catalog(catalog_key, *, provider, base_url=None, model_id=None, **overrides):
	"""A ``Decision Deployment`` row (as ``load_chain`` queries it) derived from a catalog entry."""
	entry = catalog.get_catalog_entry(catalog_key)
	assert entry is not None, catalog_key
	row = {name: None for name in deployment_loader._ROW_FIELDS}
	row.update(
		name=f"dd-{catalog_key}",
		deployment_key=f"dd-{catalog_key}",
		deployment_name=entry.label,
		decision_model=MODEL_KEY,
		provider=provider,
		provider_model_id=model_id or entry.provider_model_id or "model-1",
		wire_protocol=entry.wire_protocol,
		endpoint_path=entry.endpoint_path,
		base_url_override=base_url,
		priority=100,
		health_status="healthy",
		supports_select=int(entry.capabilities["supports_select"]),
		supports_judge=int(entry.capabilities["supports_judge"]),
		supports_score=int(entry.capabilities["supports_score"]),
		supports_parallel_questions=int(entry.capabilities["supports_parallel_questions"]),
		supports_probabilities=int(entry.capabilities["supports_probabilities"]),
		supports_confidence=int(entry.capabilities["supports_confidence"]),
		adapter_override=entry.adapter_id,
	)
	row.update(overrides)
	return row


def build_request():
	questions = (
		Question("urgent", QuestionKind.JUDGE, "Does this need urgent attention?"),
		Question("dept", QuestionKind.SELECT, "Which team?", (Option("returns", "Refunds"), Option("shipping", "Delays"))),
		Question("anger", QuestionKind.SCORE, "How angry?", (Option("calm", "Calm"), Option("angry", "Angry"))),
	)
	policy = DecisionPolicy(policy_id="mock-contract", questions=questions, state_bindings=(StateBinding("request", "$"),))
	return DecisionRequest(policy=policy, state="Order is late and damaged.", candidate_source=CandidateSource.POLICY_OPTIONS)


class Harness:
	"""Patches the edges for one test; ``chain(rows)`` runs the real loader."""

	def __init__(self, providers: list[SimpleNamespace]):
		self.providers = {provider.name: provider for provider in providers}
		self.logs = LogRecorder()
		self._stack = ExitStack()

	def __enter__(self):
		stack = self._stack
		stack.__enter__()

		def get_doc(doctype, name=None, *args, **kwargs):
			return self.providers[name]

		def throw(message, *args, **kwargs):
			raise frappe.ValidationError(str(message))

		def get_hooks(hook, default=None, app_name=None):
			import huf.hooks

			return getattr(huf.hooks, hook, default)

		for attribute, value in (
			("get_installed_apps", lambda *a, **k: ["huf"]), ("get_hooks", get_hooks),
			("get_doc", get_doc), ("throw", throw), ("logger", lambda *a, **k: self.logs),
			("log_error", lambda *a, **k: self.logs._add(*a, **k)), ("_dict", _AttrDict), ("_", lambda text: text),
		):
			if not hasattr(frappe, attribute) or attribute not in ("_dict", "_"):
				stack.enter_context(patch.object(frappe, attribute, value, create=True))
		stack.enter_context(patch("huf.ai.provider_security._", lambda text: text, create=True))
		# keep retry backoff test-fast
		stack.enter_context(patch("huf.ai.decision.transports.http_base.BACKOFF_BASE_SECONDS", 0.01))
		return self

	def __exit__(self, *exc):
		return self._stack.__exit__(*exc)

	def chain(self, rows, *, pinned=None):
		context = {
			"identity": catalog_identity(),
			"family_adapter_id": "jev_system_one",
			"family_capabilities": deployment_loader._family_capabilities(
				json.dumps({"probabilities": True, "confidence": True, "input_modalities": ["text", "json"]})
			),
			"rows": rows,
		}
		with patch.object(deployment_loader, "_load_model_context", return_value=context):
			return deployment_loader.load_chain(decision_model=MODEL_KEY, pinned_deployment=pinned)

	def evaluate(self, rows, *, pinned=None):
		"""Run the policy against the first candidate; returns ``(response, elapsed_seconds)``."""
		chain = self.chain(rows, pinned=pinned)
		assert chain.candidates, "loader produced no candidate"
		started = time.monotonic()
		response = DecisionRuntime().evaluate(build_request(), chain.candidates[0].backend)
		return response, time.monotonic() - started

	def logged(self) -> str:
		return "\n".join(self.logs.lines)


def catalog_identity():
	from huf.ai.decision.types import DecisionIdentity

	return DecisionIdentity(model_class="System One", model_family="Mock", canonical_model=MODEL_KEY, canonical_version="1")
