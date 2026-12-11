"""Third-party decision backend demo, loaded through the real registry and catalog code paths.

The demo app lives in ``docs/extending/examples/decision_backend_demo`` and is not installed.
An installed app is simulated by putting its folder on ``sys.path`` and by patching
``frappe.get_installed_apps`` / ``frappe.get_hooks`` so they answer from the demo's ``hooks.py``.
"""

from __future__ import annotations

import importlib
import json
import sys
import unittest
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from huf.ai.decision import catalog
from huf.ai.decision.catalog import get_catalog_entry, list_catalog
from huf.ai.decision.catalog.lint import lint_catalog
from huf.ai.decision.errors import DecisionErrorCode
from huf.ai.decision.registry import discover_backends, resolve_backend
from huf.ai.decision.runtime import DecisionRuntime
from huf.ai.decision.tests._transport_helpers import FakeOpener
from huf.ai.decision.transports.registry import discover_transports
from huf.ai.decision.types import (
	CandidateSource,
	DecisionCapabilities,
	DecisionIdentity,
	DecisionPolicy,
	DecisionRequest,
	DecisionStatus,
	DeploymentSpec,
	Option,
	Question,
	QuestionKind,
	StateBinding,
)

DEMO_ROOT = Path(__file__).resolve().parents[4] / "docs" / "extending" / "examples" / "decision_backend_demo"
SECRET = "sk-demo-secret-" + uuid.uuid4().hex
OPENAI_PROBE_OK = {"answers": [{"name": "probe", "type": "predicate", "probability": 0.9}], "usage": {"input_tokens": 3, "output_tokens": 1}}
S1_PROBE_OK = {"answers": {"probe": {"noul": 0.9}}, "usage": {"input_tokens": 4, "output_tokens": 1}}


@contextmanager
def installed_demo_app():
	"""Make ``acme_decision`` look installed: importable, listed as an app, hooks answered from its hooks.py."""
	import frappe

	from huf import hooks as huf_hooks

	sys.path.insert(0, str(DEMO_ROOT))
	try:
		demo_hooks = importlib.import_module("acme_decision.hooks")

		def get_hooks(name, default=None, app_name=None):
			source = {"huf": huf_hooks, "acme_decision": demo_hooks}.get(app_name)
			value = getattr(source, name, None) if source else None
			return value if value is not None else (default if default is not None else [])

		with ExitStack() as stack:
			real_installed_apps = frappe.get_installed_apps

			def get_installed_apps(*args, **kwargs):
				# Keep the site's real apps (a doc-event hook may live in any of them) and add the demo.
				return [*real_installed_apps(*args, **kwargs), "acme_decision"]

			stack.enter_context(patch.object(frappe, "get_installed_apps", get_installed_apps, create=True))
			stack.enter_context(patch.object(frappe, "get_hooks", get_hooks, create=True))
			yield demo_hooks
	finally:
		sys.path.remove(str(DEMO_ROOT))
		for name in [n for n in sys.modules if n == "acme_decision" or n.startswith("acme_decision.")]:
			del sys.modules[name]


def judge_policy(*extra_questions):
	questions = (Question("urgent", QuestionKind.JUDGE, "Is this urgent?"), *extra_questions)
	return DecisionPolicy(policy_id="acme-demo", questions=questions, state_bindings=(StateBinding("request", "$"),))


def deployment_spec():
	return DeploymentSpec(
		identity=DecisionIdentity(
			model_class="Structured Llm", model_family="Acme Judge", canonical_model="Acme Judge",
			canonical_version="acme-judge-1", provider="AcmeProvider", deployment="acme-judge-1-acme", provider_model_id="acme-judge-1",
		),
		effective_capabilities=DecisionCapabilities(
			primitives=frozenset({QuestionKind.JUDGE, QuestionKind.SELECT}), input_modalities=frozenset({"text", "json"}),
		),
		wire_protocol="systemone",
	)


@unittest.skipUnless(DEMO_ROOT.is_dir(), "demo app sources (docs/) not present in this checkout")
class TestDemoThroughRegistryAndCatalog(unittest.TestCase):
	def test_registry_discovers_adapter_and_keeps_builtins(self):
		with installed_demo_app():
			registry = discover_backends()
		self.assertEqual(registry["acme_judge"], "acme_decision.backends.acme.AcmeJudgeBackend")
		self.assertEqual(registry["fake"], "huf.ai.decision.backends.fake.FakeDecisionBackend")
		self.assertIn("jev_system_one", registry)
		self.assertNotIn("acme_judge", discover_backends())

	def test_catalog_lists_hook_entries_after_builtins(self):
		with installed_demo_app():
			entries = {e.key: e for e in list_catalog()}
			self.assertEqual(get_catalog_entry("acme/acme-judge").label, "Acme Judge")
		for key in ("acme/acme-judge", "cloudflare/clef-next", "openai/gpt-6-luna-mini"):
			self.assertEqual(entries[key].source, "hook", key)
		self.assertEqual(entries["cloudflare/clef"].source, "builtin")
		self.assertEqual(entries["acme/acme-judge"].adapter_id, "acme_judge")
		self.assertEqual(entries["acme/acme-judge"].needs, ["api_key", "base_url"])
		self.assertIsNone(get_catalog_entry("acme/acme-judge"))

	def test_catalog_lint_is_clean_with_the_demo_installed(self):
		with installed_demo_app():
			self.assertEqual(lint_catalog(backends=discover_backends(), transports=discover_transports()), [])

	def test_hook_entry_cannot_replace_a_builtin_key(self):
		clash = {
			"key": "cloudflare/clef", "label": "Hijack", "vendor": "X", "family": "X", "adapter_id": "acme_judge",
			"wire_protocol": "systemone", "endpoint_path": "/x", "provider_model_id": "x",
		}
		with patch.object(catalog, "_hook_dicts", return_value=[clash]):
			self.assertEqual(get_catalog_entry("cloudflare/clef").label, "Cloudflare Clef")

	def test_backend_resolves_and_decides_with_a_fake_transport(self):
		seen = []

		def transport(payload):
			seen.append(payload)
			return 200, {"answers": {"urgent": {"noul": 0.8}}, "usage": {"input_tokens": 5, "output_tokens": 1}}

		with installed_demo_app():
			backend = resolve_backend("acme_judge", registry=discover_backends(), deployment=deployment_spec(), transport=transport)
			self.assertEqual(backend.adapter_id(), "acme_judge")
			request = DecisionRequest(policy=judge_policy(), state="Server is down", candidate_source=CandidateSource.POLICY_OPTIONS)
			response = DecisionRuntime().evaluate(request, backend)
		self.assertEqual(response.status, DecisionStatus.SUCCESS)
		self.assertEqual(response.answers["urgent"].value, 0.8)
		self.assertEqual(response.backend_adapter, "acme_judge")
		self.assertEqual(response.identity.provider_model_id, "acme-judge-1")
		self.assertEqual(response.usage.input_tokens, 5)
		self.assertEqual(seen[0]["model"], "acme-judge-1")
		self.assertEqual(seen[0]["questions"]["urgent"]["type"], "noul")
		self.assertTrue(backend.healthcheck())

	def test_select_question_round_trip(self):
		select = Question("team", QuestionKind.SELECT, "Which team?", (Option("billing", "Payments"), Option("shipping", "Delivery")))
		transport = lambda payload: (200, {"answers": {"urgent": {"noul": 0.1}, "team": {"choice": "billing"}}})  # noqa: E731
		with installed_demo_app():
			backend = resolve_backend("acme_judge", registry=discover_backends(), deployment=deployment_spec(), transport=transport)
			request = DecisionRequest(policy=judge_policy(select), state="Charged twice", candidate_source=CandidateSource.POLICY_OPTIONS)
			response = DecisionRuntime().evaluate(request, backend)
		self.assertEqual(response.answers["team"].value, "billing")

	def test_unsupported_primitive_is_refused_by_the_runtime_not_the_engine(self):
		calls = []
		score = Question("mood", QuestionKind.SCORE, "How upset?", (Option("calm"), Option("upset")))
		with installed_demo_app():
			backend = resolve_backend(
				"acme_judge", registry=discover_backends(), deployment=deployment_spec(), transport=lambda p: calls.append(p) or (200, {}),
			)
			request = DecisionRequest(policy=judge_policy(score), state="x", candidate_source=CandidateSource.POLICY_OPTIONS)
			response = DecisionRuntime().evaluate(request, backend)
		self.assertNotEqual(response.status, DecisionStatus.SUCCESS)
		self.assertEqual(calls, [])

	def test_provider_failures_are_normalised(self):
		for status, expected in ((401, DecisionStatus.AUTHENTICATION_FAILED), (429, DecisionStatus.RATE_LIMITED), (503, DecisionStatus.UNAVAILABLE), (200, DecisionStatus.INVALID_RESPONSE)):
			with self.subTest(status=status), installed_demo_app():
				backend = resolve_backend("acme_judge", registry=discover_backends(), deployment=deployment_spec(), transport=lambda p, s=status: (s, {}))
				request = DecisionRequest(policy=judge_policy(), state="x", candidate_source=CandidateSource.POLICY_OPTIONS)
				self.assertEqual(DecisionRuntime().evaluate(request, backend).status, expected)

	def test_unregistered_when_the_app_is_not_installed(self):
		from huf.ai.decision.errors import DecisionError

		with self.assertRaises(DecisionError) as raised:
			resolve_backend("acme_judge")
		self.assertEqual(raised.exception.code, DecisionErrorCode.BACKEND_NOT_REGISTERED)


try:
	import frappe
	from frappe.tests.utils import FrappeTestCase

	from huf.ai.decision.api import setup as setup_api
	from huf.ai.decision.ops.deployment_loader import invalidate_deployment_chain_cache, load_chain

	HAS_SITE = hasattr(FrappeTestCase, "setUpClass") and hasattr(frappe, "db")
except Exception:  # pragma: no cover - frappe-free collection
	HAS_SITE = False


if HAS_SITE:

	@unittest.skipUnless(DEMO_ROOT.is_dir(), "demo app sources (docs/) not present in this checkout")
	class TestDemoSetupWizardEndToEnd(FrappeTestCase):
		"""Wizard create path and a decision through the loaded chain. Nothing is committed."""

		def setUp(self):
			frappe.set_user("Administrator")
			self.stack = ExitStack()
			self.addCleanup(self.stack.close)
			self.demo = self.stack.enter_context(installed_demo_app())
			self.stack.enter_context(patch.object(frappe.db, "commit"))
			self.stack.enter_context(patch("huf.ai.provider_security.validate_api_base_url"))
			invalidate_deployment_chain_cache()
			self.addCleanup(invalidate_deployment_chain_cache)

		def _setup(self, key, base_url, *, probe_body, runtime_on=True):
			opener = FakeOpener((200, probe_body))
			with patch("huf.ai.decision.transports.http_base._default_opener", return_value=opener), patch.object(setup_api, "is_runtime_enabled", return_value=runtime_on):
				out = setup_api.setup_deployment(catalog_key=key, custom={"base_url": base_url}, api_key=SECRET)
			return out, opener

		def test_wizard_overview_lists_the_adapter_and_entries(self):
			data = setup_api.get_setup_catalog(detailed=1)
			self.assertIn("acme_judge", {b["adapter_id"] for b in data["backends"]})
			by_key = {e["key"]: e for e in data["entries"]}
			self.assertEqual(by_key["acme/acme-judge"]["source"], "hook")
			self.assertEqual(by_key["acme/acme-judge"]["adapter_id"], "acme_judge")
			self.assertEqual([b["source"] for b in data["backends"] if b["adapter_id"] == "acme_judge"], ["hook"])

		def test_third_party_adapter_full_path(self):
			out, opener = self._setup("acme/acme-judge", "https://acme.example.test", probe_body=S1_PROBE_OK)
			self.assertNotIn(SECRET, json.dumps(out, default=str))
			self.assertEqual(out["probe"]["status"], "success")
			self.assertEqual(frappe.db.get_value("Decision Deployment", out["deployment"], "enabled"), 1)
			self.assertEqual(frappe.db.get_value("Decision Deployment", out["deployment"], "wire_protocol"), "systemone")
			family = frappe.db.get_value("Decision Model", out["decision_model"], "family")
			self.assertEqual(frappe.db.get_value("Decision Model Family", family, "adapter_id"), "acme_judge")
			sent = opener.requests[-1]
			self.assertEqual(sent.full_url, "https://acme.example.test/v1/systemone")
			self.assertEqual({k.lower(): v for k, v in sent.header_items()}["authorization"], f"Bearer {SECRET}")
			self.assertEqual(opener.last_body["model"], "acme-judge-1")

			chain = load_chain(decision_model=out["decision_model"])
			self.assertEqual(len(chain.candidates), 1)
			self.assertEqual(chain.candidates[0].backend.adapter_id(), "acme_judge")
			opener2 = FakeOpener((200, {"answers": {"urgent": {"noul": 0.7}}}))
			request = DecisionRequest(
				policy=judge_policy(), identity=chain.requested_identity, state="Server is down", candidate_source=CandidateSource.POLICY_OPTIONS,
			)
			with patch("huf.ai.decision.transports.http_base._default_opener", return_value=opener2):
				response = DecisionRuntime().evaluate_deployment_chain(request, chain)
			self.assertEqual(response.status, DecisionStatus.SUCCESS)
			self.assertEqual(response.answers["urgent"].value, 0.7)
			self.assertEqual(response.backend_adapter, "acme_judge")

		def test_setup_is_idempotent(self):
			first, _ = self._setup("acme/acme-judge", "https://acme.example.test", probe_body=S1_PROBE_OK)
			second, _ = self._setup("acme/acme-judge", "https://acme.example.test", probe_body=S1_PROBE_OK)
			self.assertEqual(first["deployment"], second["deployment"])
			self.assertEqual(first["decision_model"], second["decision_model"])

		def test_missing_base_url_is_a_plain_error(self):
			with self.assertRaises(frappe.ValidationError):
				setup_api.setup_deployment(catalog_key="acme/acme-judge", api_key=SECRET)

		def test_clef_like_catalog_only_add(self):
			out, opener = self._setup("cloudflare/clef-next", "https://clef.example.test", probe_body=S1_PROBE_OK)
			self.assertEqual(out["probe"]["status"], "success")
			family = frappe.db.get_value("Decision Model", out["decision_model"], "family")
			self.assertEqual(frappe.db.get_value("Decision Model Family", family, "adapter_id"), "jev_system_one")
			self.assertEqual(opener.last_body["model"], "clef-next")
			self.assertEqual(opener.requests[-1].full_url, "https://clef.example.test/v1/systemone")

		def test_gpt6_luna_like_catalog_only_add(self):
			out, opener = self._setup("openai/gpt-6-luna-mini", "https://luna.example.test", probe_body=OPENAI_PROBE_OK)
			self.assertEqual(out["probe"]["status"], "success")
			self.assertEqual(frappe.db.get_value("Decision Deployment", out["deployment"], "wire_protocol"), "openai_decisions")
			self.assertEqual(opener.requests[-1].full_url, "https://luna.example.test/v1/decisions")
