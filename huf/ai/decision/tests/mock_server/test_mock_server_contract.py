# ruff: noqa: S101, S105, S310, S603, TRY003, RUF012, B007
"""Contract tests: the real loader -> registry -> SystemOneBackend -> transport path against a stub server.

No site, no network beyond 127.0.0.1. Deployments are data built from catalog entries; the stub
(``server.MockDecisionServer``) speaks ``/v1/systemone`` and ``/v1/decisions`` and can be scripted
to time out, rate limit, fail, return malformed bodies, reject credentials or stall mid-body.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe

from huf.ai.decision.backends.jev import SystemOneBackend
from huf.ai.decision.errors import DecisionError
from huf.ai.decision.ops import deployment_loader
from huf.ai.decision.tests.mock_server.harness import SECRET, STYLES, Harness, provider_doc, row_from_catalog
from huf.ai.decision.tests.mock_server.server import Behavior, MockDecisionServer
from huf.ai.decision.transports import build_transport, litellm_sdk
from huf.ai.decision.transports.base import (
	TransportAuthError,
	TransportConfigError,
	TransportTimeout,
	TransportUnavailable,
	classify_status,
)
from huf.ai.decision.transports.litellm_proxy import (
	LiteLLMProxyDecisionsTransport,
	LiteLLMProxySystemOneTransport,
)
from huf.ai.decision.transports.openai_decisions_http import OpenAIDecisionsTransport
from huf.ai.decision.transports.registry import get_transport_class, list_transports
from huf.ai.decision.transports.systemone_http import SystemOneTransport

PROVIDER = "Mock Provider"
REPO_ROOT = Path(__file__).resolve().parents[5]


class ContractCase(unittest.TestCase):
	"""Starts a stub server and a harness; every test ends by asserting the key never leaked."""

	server_kwargs: dict = {}

	def setUp(self):
		self.server = MockDecisionServer(api_keys={SECRET}, **self.server_kwargs).start()
		self.addCleanup(self.server.stop)
		self.provider = provider_doc(PROVIDER)
		self.harness = Harness([self.provider])
		self.harness.__enter__()
		self.addCleanup(self.harness.__exit__, None, None, None)
		self.addCleanup(self.assertNoSecretInLogs)

	def assertNoSecretInLogs(self):
		self.assertNotIn(SECRET, self.harness.logged())

	def row(self, style_or_key, **overrides):
		key = STYLES.get(style_or_key, style_or_key)
		overrides.setdefault("base_url", self.server.base_url if self.server._httpd else None)
		return row_from_catalog(key, provider=PROVIDER, **overrides)

	def run_row(self, row):
		response, elapsed = self.harness.evaluate([row])
		self.assertNotIn(SECRET, repr(response))
		return response, elapsed


class TestStyleMatrix(ContractCase):
	def test_every_style_succeeds_through_the_real_path(self):
		for style, key in STYLES.items():
			with self.subTest(style=style):
				self.server.requests.clear()
				response, _ = self.run_row(self.row(style))
				self.assertEqual(response.status.value, "success", style)
				self.assertEqual(set(response.answers), {"urgent", "dept", "anger"})
				self.assertEqual(response.answers["dept"].value, "returns")
				self.assertEqual(response.answers["anger"].value, "calm")
				self.assertEqual((response.usage.input_tokens, response.usage.output_tokens), (11, 3))
				self.assertEqual(self.server.paths(), [self.row(style)["endpoint_path"]])
				self.assertEqual(self.server.requests[0].headers["authorization"], f"Bearer {SECRET}")

	def test_wire_shapes_match_the_documented_contracts(self):
		self.run_row(self.row("jev"))
		self.run_row(self.row("gpt-6-luna"))
		systemone, decisions = (item.body for item in self.server.requests)
		self.assertEqual(set(systemone), {"model", "state", "questions"})
		self.assertEqual(systemone["questions"]["urgent"]["type"], "noul")
		self.assertEqual(systemone["model"], "jev-latest")
		self.assertEqual(set(decisions), {"model", "input", "questions"})
		self.assertEqual([q["type"] for q in decisions["questions"]], ["predicate", "choice", "score"])
		self.assertIn("Order is late and damaged.", decisions["input"])

	def test_transport_classes_follow_wire_protocol(self):
		for style, expected in (("jev", SystemOneTransport), ("clef", SystemOneTransport), ("gpt-6-luna", OpenAIDecisionsTransport)):
			transport = build_transport(_doc(self.row(style)), timeout=5.0)
			self.assertIs(type(transport), expected, style)

	def test_vendor_quirks_are_configuration_only(self):
		self.server.stop()
		with MockDecisionServer(api_keys={SECRET}, auth_header="x-api-key", auth_scheme="") as custom:
			self.provider.api_base_url = custom.base_url
			row = self.row(
				"perplexity", base_url=None,
				transport_config_json=json.dumps({"auth_header": "x-api-key", "auth_scheme": "", "headers": {"X-Tenant": "acme"}}),
			)
			response, _ = self.run_row(row)
			self.assertEqual(response.status.value, "success")
			self.assertEqual(custom.requests[0].headers["x-api-key"], SECRET)
			self.assertEqual(custom.requests[0].headers["x-tenant"], "acme")
			self.assertNotIn("authorization", custom.requests[0].headers)

	def test_model_field_override_for_decisions_wire(self):
		row = self.row("gpt-6-luna", transport_config_json=json.dumps({"model_field": "deployment"}))
		response, _ = self.run_row(row)
		self.assertEqual(response.status.value, "success")
		body = self.server.requests[0].body
		self.assertNotIn("model", body)
		self.assertEqual(body["deployment"], "gpt-6-luna")

	def test_litellm_proxies_are_plain_http_deployments(self):
		alias = json.dumps({"litellm_model": "cloudflare/clef-flash"})
		for key, cls in (("litellm/proxy", LiteLLMProxySystemOneTransport), ("litellm/proxy-decisions", LiteLLMProxyDecisionsTransport)):
			with self.subTest(key=key):
				self.server.requests.clear()
				row = self.row(key, model_id="proxy-model", transport_config_json=alias)
				self.assertIs(type(build_transport(_doc(row), timeout=5.0)), cls)
				response, _ = self.run_row(row)
				self.assertEqual(response.status.value, "success")
				self.assertEqual(self.server.requests[0].body["model"], "cloudflare/clef-flash")
				self.assertEqual(self.server.requests[0].path, row["endpoint_path"])

	def test_backend_is_resolved_from_data_not_vendor_code(self):
		chain = self.harness.chain([self.row("clef-flash")])
		backend = chain.candidates[0].backend
		self.assertIsInstance(backend, SystemOneBackend)
		self.assertEqual(backend.identity.provider_model_id, "clef-flash")
		self.assertEqual(backend.identity.deployment, "dd-cloudflare/clef-flash")


class TestFailureModes(ContractCase):
	def test_auth_failures_map_without_retry(self):
		for label, key in (("401", "not-the-key"), ("403", "forbidden-key")):
			with self.subTest(label=label):
				self.server.forbidden_keys = {"forbidden-key"}
				self.server.requests.clear()
				self.provider.get_password = lambda field, raise_exception=False, key=key: key
				for style in ("jev", "gpt-6-luna"):
					response, _ = self.run_row(self.row(style))
					self.assertEqual(response.status.value, "authentication_failed", style)
				self.assertEqual(len(self.server.requests), 2, "auth failures must not be retried")

	def test_rate_limit_maps_once_and_does_not_block_on_retry_after(self):
		self.server.script(Behavior.http_status(429, retry_after="30"))
		response, elapsed = self.run_row(self.row("clef"))
		self.assertEqual(response.status.value, "rate_limited")
		self.assertEqual(len(self.server.requests), 1)
		self.assertLess(elapsed, 5.0, "must not sleep for Retry-After inside the request path")

	def test_rate_limit_on_decisions_wire(self):
		self.server.script(Behavior.http_status(429, retry_after="Wed, 21 Oct 2026 07:28:00 GMT"))
		response, _ = self.run_row(self.row("gpt-6-luna"))
		self.assertEqual(response.status.value, "rate_limited")

	def test_5xx_is_retried_within_budget_then_unavailable(self):
		for status in (500, 502, 503):
			with self.subTest(status=status):
				self.server.requests.clear()
				self.server.script(*[Behavior.http_status(status)] * 3)
				response, _ = self.run_row(self.row("jev"))
				self.assertEqual(response.status.value, "unavailable")
				self.assertEqual(len(self.server.requests), 3)  # 1 try + default 2 retries

	def test_5xx_then_success_recovers(self):
		self.server.script(Behavior.http_status(503), Behavior.ok())
		response, _ = self.run_row(self.row("clef-flash"))
		self.assertEqual(response.status.value, "success")
		self.assertEqual(len(self.server.requests), 2)

	def test_max_retries_zero_means_single_attempt(self):
		self.server.script(Behavior.http_status(500), Behavior.ok())
		response, _ = self.run_row(self.row("jev", transport_config_json=json.dumps({"max_retries": 0})))
		self.assertEqual(response.status.value, "unavailable")
		self.assertEqual(len(self.server.requests), 1)

	def test_other_4xx_is_an_invalid_response_and_not_retried(self):
		for status in (400, 404, 422):
			with self.subTest(status=status):
				self.server.requests.clear()
				self.server.script(Behavior.http_status(status))
				response, _ = self.run_row(self.row("jev"))
				self.assertEqual(response.status.value, "invalid_response")
				self.assertEqual(len(self.server.requests), 1)

	def test_malformed_bodies_on_both_wires(self):
		cases = {
			"html": b"<html>oops</html>",
			"json list": b"[1, 2]",
			"empty object": b"{}",
			"no answers": json.dumps({"usage": {}}).encode(),
			"answers null": json.dumps({"answers": None}).encode(),
			"truncated json": b'{"answers": {"urgent"',
			"binary": b"\xff\xfe\x00",
		}
		for style in ("jev", "gpt-6-luna"):
			for label, raw in cases.items():
				with self.subTest(style=style, body=label):
					self.server.script(Behavior.malformed(raw))
					response, _ = self.run_row(self.row(style))
					self.assertEqual(response.status.value, "invalid_response")

	def test_decisions_answers_that_do_not_match_the_question_set(self):
		bad = {
			"unknown name": [{"name": "zzz", "type": "predicate", "probability": 1}],
			"wrong type": [{"name": "urgent", "type": "score", "score": 1}],
			"missing answers": [{"name": "urgent", "type": "predicate", "probability": 1}],
			"non numeric": [{"name": "urgent", "type": "predicate", "probability": "yes"}],
		}
		for label, answers in bad.items():
			with self.subTest(case=label):
				self.server.script(Behavior.malformed(json.dumps({"answers": answers}).encode()))
				response, _ = self.run_row(self.row("gpt-6-luna"))
				self.assertEqual(response.status.value, "invalid_response")

	def test_slow_provider_times_out_without_retry(self):
		self.server.script(Behavior.hang(5.0))
		response, elapsed = self.run_row(self.row("jev", latency_budget_ms=250))
		self.assertEqual(response.status.value, "timeout")
		self.assertLess(elapsed, 3.0)
		self.assertEqual(len(self.server.requests), 1)

	def test_slow_stream_times_out_mid_body(self):
		for style in ("clef", "gpt-6-luna"):
			with self.subTest(style=style):
				self.server.requests.clear()
				self.server.script(Behavior.slow_stream(5.0))
				response, elapsed = self.run_row(self.row(style, latency_budget_ms=250))
				self.assertEqual(response.status.value, "timeout")
				self.assertLess(elapsed, 3.0)

	def test_connection_refused_is_unavailable(self):
		row = self.row("jev")
		self.server.stop()
		response, _ = self.run_row(row)
		self.assertEqual(response.status.value, "unavailable")

	def test_unknown_route_is_an_invalid_response(self):
		response, _ = self.run_row(self.row("jev", endpoint_path="/v1/nope"))
		self.assertEqual(response.status.value, "invalid_response")

	def test_missing_api_key_skips_the_deployment(self):
		self.provider.get_password = lambda field, raise_exception=False: None
		chain = self.harness.chain([self.row("jev")])
		self.assertEqual(chain.candidates, ())
		self.assertNotIn("Bearer", self.harness.logged())

	def test_auth_failure_falls_through_to_next_deployment_in_chain(self):
		good = provider_doc("Good Provider")
		bad = provider_doc("Bad Provider", api_key="wrong")
		self.harness.providers.update({good.name: good, bad.name: bad})
		rows = [
			row_from_catalog("cloudflare/clef", provider=bad.name, base_url=self.server.base_url, priority=1, is_default_for_model=1),
			row_from_catalog("typesafe/jev-latest", provider=good.name, base_url=self.server.base_url, priority=2),
		]
		chain = self.harness.chain(rows)
		self.assertEqual(len(chain.candidates), 2)
		self.assertEqual(chain.fallback_chain, ("dd-cloudflare/clef", "dd-typesafe/jev-latest"))


class TestTransportErrorSemantics(ContractCase):
	def transport(self, style="jev", **overrides):
		return build_transport(_doc(self.row(style, **overrides)), timeout=5.0)

	def test_http_statuses_are_returned_not_raised(self):
		for status in (401, 403, 429, 400):
			with self.subTest(status=status):
				self.server.script(Behavior.http_status(status))
				code, body = self.transport()({"model": "m", "state": "s", "questions": {}})
				self.assertEqual((code, dict(body)), (status, {"error_summary": f"HTTP {status}: scripted"}))

	def test_retry_flags(self):
		self.assertEqual(classify_status(401), ("auth_failed", False))
		self.assertEqual(classify_status(403), ("auth_failed", False))
		self.assertEqual(classify_status(429), ("rate_limited", True))
		self.assertEqual(classify_status(408), ("timeout", True))
		self.assertEqual(classify_status(503), ("unavailable", True))
		self.assertEqual(classify_status(400), ("bad_request", False))
		self.assertTrue(TransportTimeout().retryable)
		self.assertTrue(TransportUnavailable().retryable)
		self.assertFalse(TransportAuthError().retryable)
		self.assertFalse(TransportConfigError("x").retryable)

	def test_timeout_and_connection_errors_raise_retryable_transport_errors(self):
		self.server.script(Behavior.hang(5.0))
		with self.assertRaises(TransportTimeout) as raised:
			self.transport(latency_budget_ms=200)({"model": "m", "state": "s", "questions": {}})
		self.assertTrue(raised.exception.retryable)
		self.assertIsInstance(raised.exception, TimeoutError)
		unreachable = self.transport()
		self.server.stop()
		with self.assertRaises(TransportUnavailable) as raised:
			unreachable({"model": "m", "state": "s", "questions": {}})
		self.assertTrue(raised.exception.retryable)
		self.assertIsInstance(raised.exception, ConnectionError)

	def test_healthcheck_reports_without_leaking_the_key(self):
		self.assertEqual(self.transport().healthcheck(), (True, "ok"))
		self.assertEqual(self.transport("gpt-6-luna").healthcheck(), (True, "ok"))
		self.server.script(Behavior.http_status(401))
		ok, message = self.transport().healthcheck()
		self.assertFalse(ok)
		self.assertIn("authentication failed", message)
		self.server.script(Behavior.hang(5.0))
		self.assertEqual(self.transport(latency_budget_ms=200).healthcheck(), (False, "timeout"))
		self.server.script(Behavior.malformed(b"nope"))
		self.assertEqual(self.transport().healthcheck(), (False, "unexpected response shape"))
		self.assertNotIn(SECRET, message)

	def test_error_bodies_from_the_provider_are_never_surfaced(self):
		echo = {"error": {"message": f"bad key {SECRET}"}}
		self.server.script(Behavior.http_status(500, body=echo), Behavior.http_status(500, body=echo), Behavior.http_status(500, body=echo))
		response, _ = self.run_row(self.row("jev"))
		self.assertEqual(response.status.value, "unavailable")
		self.assertNotIn(SECRET, repr(response))


class TestSecretMasking(ContractCase):
	def test_reprs_and_logs_never_contain_the_key(self):
		transport = build_transport(_doc(self.row("jev")), timeout=5.0)
		self.assertNotIn(SECRET, repr(transport.settings))
		self.assertNotIn(SECRET, str(transport.settings))
		self.assertIn(SECRET, transport.settings.headers["Authorization"], "key is sent on the wire")
		self.assertEqual(self.harness.chain([self.row("jev")]).candidates[0].backend.identity.provider, PROVIDER)
		chain = self.harness.chain([self.row("jev")])
		self.assertNotIn(SECRET, repr(chain))
		self.assertNotIn(SECRET, repr(chain.candidates[0].identity))

	def test_server_actually_received_the_key(self):
		self.run_row(self.row("clef"))
		self.assertEqual(self.server.requests[0].headers["authorization"], f"Bearer {SECRET}")

	def test_secret_like_headers_in_transport_config_are_rejected_and_not_echoed(self):
		for header in ("X-Api-Key", "Authorization", "X-Token", "Proxy-Password", "X-Secret"):
			with self.subTest(header=header):
				row = self.row("jev", transport_config_json=json.dumps({"headers": {header: SECRET}}))
				self.assertEqual(self.harness.chain([row]).candidates, ())
				with self.assertRaises(TransportConfigError) as raised:
					build_transport(_doc(row), timeout=5.0)
				self.assertNotIn(SECRET, str(raised.exception))
				self.assertEqual(len(self.server.requests), 0)

	def test_invalid_config_is_skipped_with_a_safe_log_line(self):
		for raw in ('{"auth_header": "bad header"}', '{"unknown": 1}', "[1]", "{broken", '{"max_retries": 99}'):
			with self.subTest(raw=raw):
				self.assertEqual(self.harness.chain([self.row("jev", transport_config_json=raw)]).candidates, ())

	def test_failures_of_every_kind_leave_no_key_in_logs(self):
		scenarios = [Behavior.http_status(401), Behavior.http_status(429), Behavior.http_status(500)] * 1
		scenarios += [Behavior.malformed(b"x"), Behavior.malformed(json.dumps({"echo": SECRET}).encode())]
		for behavior in scenarios:
			self.server.script(behavior)
			self.run_row(self.row("gpt-6-luna", transport_config_json=json.dumps({"max_retries": 0})))
		self.server.script(Behavior.hang(5.0))
		self.run_row(self.row("jev", latency_budget_ms=200))
		self.assertNotIn(SECRET, self.harness.logged())

	def test_require_key_false_is_for_local_providers_only(self):
		self.provider.get_password = lambda field, raise_exception=False: None
		row = self.row("jev", transport_config_json=json.dumps({"require_key": False}))
		self.assertEqual(self.harness.chain([row]).candidates, ())
		self.provider.is_local_llm = True
		self.server.api_keys = {""}
		response, _ = self.run_row(row)
		self.assertEqual(response.status.value, "success")
		self.assertNotIn("authorization", self.server.requests[0].headers)


class TestBaseUrlOverrideValidation(ContractCase):
	"""SSRF guard on ``base_url_override``: private targets only for local providers."""

	REJECTED = {
		"rfc1918 10/8": "https://10.0.0.5",
		"rfc1918 172.16/12": "https://172.16.4.4",
		"rfc1918 192.168/16": "https://192.168.1.10",
		"cloud metadata": "https://169.254.169.254",
		"link-local over http": "http://169.254.169.254",
		"ipv6 ula": "https://[fd00::1]",
		"ipv6 link-local": "https://[fe80::1]",
		"remote over http": "http://api.example.com",
		"ftp scheme": "ftp://api.example.com",
		"file scheme": "file:///etc/passwd",
		"no host": "https://",
		"userinfo trick": "https://api.example.com@10.0.0.5",
		"private ip in userinfo host": "https://user:pw@192.168.0.9",
	}
	#: Formerly accepted by ``validate_api_base_url``; must stay rejected.
	GAPS = {
		"ipv4-mapped ipv6 private": "https://[::ffff:10.0.0.5]",
		"ipv4-mapped metadata": "https://[::ffff:169.254.169.254]",
		"unspecified address": "https://0.0.0.0",
		"cgnat range": "https://100.64.0.1",
	}

	def settings_for(self, url, *, local=False, via="override"):
		self.provider.is_local_llm = local
		row = self.row("jev", base_url=url if via == "override" else None)
		if via == "provider":
			self.provider.api_base_url = url
		return build_transport(_doc(row), timeout=5.0)

	def test_private_and_unsafe_targets_are_rejected_for_non_local_providers(self):
		for label, url in self.REJECTED.items():
			with self.subTest(label=label):
				with self.assertRaises((frappe.ValidationError, ValueError)):
					self.settings_for(url)
		self.assertEqual(self.server.requests, [])

	def test_the_override_is_validated_even_when_the_provider_url_is_fine(self):
		self.provider.api_base_url = "https://api.example.com"
		with self.assertRaises(frappe.ValidationError):
			self.settings_for("https://10.9.9.9")

	def test_the_provider_url_is_validated_too(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings_for("https://192.168.5.5", via="provider")

	def test_local_providers_may_target_private_hosts_and_plain_http(self):
		for url in ("http://10.0.0.5", "http://192.168.1.10:8080", "http://172.20.0.2", "http://llm.internal"):
			with self.subTest(url=url):
				transport = self.settings_for(url, local=True)
				self.assertTrue(transport.settings.url.startswith(url))
		with self.assertRaises(frappe.ValidationError):
			self.settings_for("ftp://10.0.0.5", local=True)

	def test_loopback_reaches_the_stub_for_any_provider(self):
		for local in (False, True):
			self.provider.is_local_llm = local
			response, _ = self.run_row(self.row("jev"))
			self.assertEqual(response.status.value, "success")

	def test_endpoint_path_cannot_redirect_the_host(self):
		for path in ("@10.0.0.5/x", "//10.0.0.5/x"):
			with self.subTest(path=path):
				url = build_transport(_doc(self.row("jev", endpoint_path=path)), timeout=5.0).settings.url
				self.assertTrue(url.startswith(self.server.base_url + "/"), url)

	def test_a_bad_override_skips_the_deployment_instead_of_failing_the_chain(self):
		"""A deployment with an unsafe override must be skipped like any other config error."""
		rows = [self.row("jev", base_url="https://10.0.0.5", priority=1), self.row("clef", priority=2)]
		rows[0]["deployment_key"] = rows[0]["name"] = "dd-bad"
		try:
			chain = self.harness.chain(rows)
		except frappe.ValidationError as exc:
			self.fail(f"load_chain raised {type(exc).__name__} for one bad deployment; siblings are lost")
		self.assertEqual([c.identity.deployment for c in chain.candidates], ["dd-cloudflare/clef"])


def _gap_test(url):
	def test(self):
		with self.assertRaises((frappe.ValidationError, ValueError)):
			self.settings_for(url)

	test.__doc__ = f"validate_api_base_url rejects {url} for a non-local provider."
	return test


for _label, _url in TestBaseUrlOverrideValidation.GAPS.items():
	setattr(TestBaseUrlOverrideValidation, "test_gap_" + _label.replace(" ", "_").replace("-", "_"), _gap_test(_url))


class TestLiteLLMRemoval(ContractCase):
	def test_litellm_import_is_confined_to_the_two_transport_files(self):
		allowed = {"litellm_proxy.py", "litellm_sdk.py"}
		offenders = []
		for path in (REPO_ROOT / "huf" / "ai" / "decision").rglob("*.py"):
			if "tests" in path.parts or (path.name in allowed and path.parent.name == "transports"):
				continue
			try:
				tree = ast.parse(path.read_text(encoding="utf-8"))
			except (SyntaxError, UnicodeDecodeError):
				continue
			for node in ast.walk(tree):
				names = []
				if isinstance(node, ast.Import):
					names = [alias.name for alias in node.names]
				elif isinstance(node, ast.ImportFrom) and node.module:
					names = [node.module]
				if any(name == "litellm" or name.startswith("litellm.") for name in names):
					offenders.append(str(path.relative_to(REPO_ROOT)))
		self.assertEqual(offenders, [])
		self.assertNotIn("import litellm", (REPO_ROOT / "huf/ai/decision/transports/litellm_proxy.py").read_text())

	def test_blocked_litellm_leaves_every_http_path_working(self):
		with patch.dict(sys.modules, {"litellm": None}):
			info = litellm_sdk.LiteLLMSDKTransport.info
			self.assertFalse(info.available)
			self.assertIn("litellm", info.unavailable_reason)
			with self.assertRaises(ValueError):
				get_transport_class("litellm_sdk")
			listed = {item.id: item for item in list_transports()}
			self.assertFalse(listed["litellm_sdk"].available)
			for transport_id in ("systemone", "openai_decisions", "litellm_proxy_systemone", "litellm_proxy_decisions"):
				self.assertTrue(listed[transport_id].available, transport_id)
			for style in STYLES:
				response, _ = self.run_row(self.row(style))
				self.assertEqual(response.status.value, "success", style)
			for key in ("litellm/proxy", "litellm/proxy-decisions"):
				response, _ = self.run_row(self.row(key, model_id="m"))
				self.assertEqual(response.status.value, "success", key)

	def test_sdk_deployment_is_skipped_and_siblings_survive_without_litellm(self):
		rows = [self.row("jev", wire_protocol="litellm_sdk", priority=1), self.row("clef", priority=2)]
		rows[0]["deployment_key"] = rows[0]["name"] = "dd-sdk"
		with patch.dict(sys.modules, {"litellm": None}):
			chain = self.harness.chain(rows)
		self.assertEqual([c.identity.deployment for c in chain.candidates], ["dd-cloudflare/clef"])

	def test_fresh_interpreter_without_litellm_imports_and_lists_transports(self):
		code = textwrap.dedent(
			"""
			import sys
			sys.modules["litellm"] = None
			import huf.ai.decision.transports as t
			from huf.ai.decision.transports import registry, litellm_proxy, litellm_sdk
			from huf.ai.decision.backends.jev import SystemOneBackend
			infos = {i.id: i.available for i in registry.list_transports()}
			assert infos["litellm_sdk"] is False, infos
			assert all(infos[k] for k in ("systemone", "openai_decisions", "litellm_proxy_systemone", "litellm_proxy_decisions")), infos
			assert "litellm" not in {m for m in sys.modules if sys.modules[m] is not None}
			print("ok")
			"""
		)
		env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO_ROOT), os.environ.get("PYTHONPATH", "")])}
		result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120, cwd=str(REPO_ROOT))
		self.assertEqual(result.returncode, 0, result.stderr[-800:])
		self.assertIn("ok", result.stdout)

	def test_sdk_transport_errors_through_the_backend(self):
		"""The SDK transport (fake ``litellm`` that calls the stub) maps through SystemOneBackend."""
		server = self.server

		def fake_module(raises=None):
			import types
			import urllib.request

			module = types.ModuleType("litellm")

			def systemone(**kwargs):
				if raises:
					raise raises
				request = urllib.request.Request(
					server.base_url + "/v1/systemone",
					data=json.dumps({"model": kwargs["model"], "state": kwargs["state"], "questions": kwargs["questions"]}).encode(),
					headers={"Authorization": f"Bearer {kwargs['api_key']}", "Content-Type": "application/json"},
				)
				with urllib.request.urlopen(request, timeout=kwargs["timeout"]) as response:
					return json.loads(response.read())

			module.systemone = systemone
			return module

		row = self.row("jev", wire_protocol="litellm_sdk", transport_config_json=json.dumps({"litellm_model": "cloudflare/clef"}))
		expected = {
			"AuthenticationError": "authentication_failed",
			"PermissionDeniedError": "authentication_failed",
			"Timeout": "timeout",
			"APIConnectionError": "unavailable",
			"InternalServerError": "unavailable",
		}
		with patch.object(litellm_sdk, "_probe", return_value=(True, None)):
			with patch.dict(sys.modules, {"litellm": fake_module()}):
				response, _ = self.run_row(row)
				self.assertEqual(response.status.value, "success")
				self.assertEqual(server.requests[0].body["model"], "cloudflare/clef")
			for name, status in expected.items():
				with self.subTest(error=name):
					error = type(name, (Exception,), {})(f"upstream said {SECRET}")
					with patch.dict(sys.modules, {"litellm": fake_module(error)}):
						response, _ = self.run_row(row)
					self.assertEqual(response.status.value, status)

	def test_sdk_rate_limit_maps_to_rate_limited(self):
		"""The SDK RateLimitError maps to RATE_LIMITED."""
		import types

		module = types.ModuleType("litellm")

		def systemone(**kwargs):
			raise type("RateLimitError", (Exception,), {})("slow down")

		module.systemone = systemone
		row = self.row("jev", wire_protocol="litellm_sdk")
		with patch.object(litellm_sdk, "_probe", return_value=(True, None)), patch.dict(sys.modules, {"litellm": module}):
			response, _ = self.run_row(row)
		self.assertEqual(response.status.value, "rate_limited")


class TestRegistryAndBackendEdges(ContractCase):
	def test_reserved_and_unknown_wire_protocols_never_reach_the_network(self):
		for wire in ("openai_chat_json", "no_such_wire"):
			with self.subTest(wire=wire):
				self.assertEqual(self.harness.chain([self.row("jev", wire_protocol=wire)]).candidates, ())
		self.assertEqual(self.server.requests, [])

	def test_unregistered_adapter_is_skipped(self):
		self.assertEqual(self.harness.chain([self.row("jev", adapter_override="not_registered")]).candidates, ())

	def test_unconfigured_backend_reports_unavailable_not_a_crash(self):
		from huf.ai.decision.runtime import DecisionRuntime
		from huf.ai.decision.tests.mock_server.harness import build_request

		response = DecisionRuntime().evaluate(build_request(), SystemOneBackend())
		self.assertEqual(response.status.value, "unavailable")

	def test_backend_swallows_arbitrary_transport_exceptions(self):
		from huf.ai.decision.runtime import DecisionRuntime
		from huf.ai.decision.tests.mock_server.harness import build_request

		def boom(payload):
			raise RuntimeError(f"secret in message {SECRET}")

		response = DecisionRuntime().evaluate(build_request(), SystemOneBackend(transport=boom))
		self.assertEqual(response.status.value, "unavailable")
		self.assertNotIn(SECRET, repr(response))

	def test_resolve_backend_error_is_a_decision_error(self):
		from huf.ai.decision.registry import resolve_backend

		with self.assertRaises(DecisionError):
			resolve_backend("nope")


def _doc(row):
	return frappe._dict(row)


if __name__ == "__main__":
	unittest.main()
