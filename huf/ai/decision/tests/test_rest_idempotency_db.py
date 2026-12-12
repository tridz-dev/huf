"""DB-backed checks for REST idempotency: body hash survives cache eviction, scoped per credential."""

import functools
import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import decisions as rest
from huf.api.v1.responses import take_response_headers
from huf.ai.decision.api import run as run_api


@functools.cache
def _live_response_keys() -> tuple[str, ...]:
	"""The keys of a live response, taken from the serializer itself so the two cannot drift."""
	from types import SimpleNamespace as NS

	identity = NS(model_class=1, model_family=1, canonical_model=1, canonical_version=1, provider=1, deployment=1, provider_model_id=1)
	response = NS(
		status="success", answers={}, identity=identity, requested_identity=identity, backend_adapter=1,
		requested_model=1, requested_model_version=1, resolved_model=1, resolved_model_version=1,
		usage=NS(input_tokens=1, output_tokens=1, measured_cost=1, cost_source=1), latency_ms=1, error_code=1,
		policy_fallback_action=1, gate_result=1, deployment_selection_source=1, deployment_fallback_count=1,
		deployment_fallback_chain=[], error_detail=None,
	)
	return tuple(run_api._serialize_response(response, include_raw=False))


def _ctx(credential_id=None):
	mode = AuthMode.API_KEY if credential_id else AuthMode.SESSION
	return RequestContext(user="Administrator", auth_mode=mode, credential_scopes=None, credential_id=credential_id)


class TestRestIdempotencyDb(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.key = f"idem-{uuid.uuid4().hex}"

	def tearDown(self):
		frappe.db.delete("Decision Call", {"idempotency_key": self.key})

	def _runner(self, calls, api_key=None):
		def fn():
			call = frappe.get_doc({
				"doctype": "Decision Call",
				"call_id": f"idem-{uuid.uuid4().hex}",
				"status": "success",
				"surface": "API",
			}).insert(ignore_permissions=True)
			calls.append(call.name)
			rest.run_api.stamp_call(call.name, idempotency_key=self.key, api_key=api_key)
			return {
				"status": "success", "decision_call": call.name, "fallback_action": None,
				"response": dict.fromkeys(_live_response_keys()),
			}

		return fn

	def _evict(self, ctx):
		import hashlib

		scope = rest._credential_scope(ctx)
		digest = hashlib.sha256(f"{ctx.user}:{scope}:{self.key}".encode()).hexdigest()[:40]
		frappe.cache.delete_value(f"huf_dr_idem:{digest}")

	def test_fallback_after_eviction_checks_body_hash(self):
		calls, ctx = [], _ctx()
		first = rest._with_idempotency(ctx, self.key, {"policy": "p"}, self._runner(calls))
		self._evict(ctx)
		with self.assertRaises(rest.IdempotencyConflictError):
			rest._with_idempotency(ctx, self.key, {"policy": "other"}, self._runner(calls))
		replay = rest._with_idempotency(ctx, self.key, {"policy": "p"}, self._runner(calls))
		self.assertEqual(len(calls), 1)
		self.assertEqual(replay["decision_call"], first["decision_call"])
		self.assertNotIn("idempotent_replay", replay)
		self.assertEqual(take_response_headers(), {"Idempotent-Replayed": "true"})
		self.assertEqual(set(replay), set(first))
		self.assertIsNotNone(replay["response"])
		self.assertEqual(set(replay["response"]), set(_live_response_keys()))

	def test_evicted_replay_matches_live_shape_for_a_real_call(self):
		"""`rebuild_response` yields every key a live response has, with the stored values."""
		call = frappe.get_doc({
			"doctype": "Decision Call", "call_id": f"idem-{uuid.uuid4().hex}", "status": "success", "surface": "API",
			"answer_json": '{"q1": {"question_id": "q1", "kind": "judge", "value": "yes", "confidence": 0.8}}',
			"resolved_model": "m", "input_tokens": 3, "output_tokens": 4, "origin_ref": "r1-ref",
		}).insert(ignore_permissions=True)
		rebuilt = run_api.rebuild_response(call.name)
		self.assertEqual(set(rebuilt), {"status", "decision_call", "fallback_action", "response", "metadata"})
		self.assertEqual(set(rebuilt["response"]), set(_live_response_keys()))
		self.assertEqual(rebuilt["response"]["answers"]["q1"]["value"], "yes")
		self.assertEqual(rebuilt["response"]["usage"]["input_tokens"], 3)
		self.assertEqual(rebuilt["metadata"], {"origin_ref": "r1-ref"})
		frappe.delete_doc("Decision Call", call.name, force=True, ignore_permissions=True)

	def test_other_credential_does_not_replay(self):
		calls = []
		admin, plain = _ctx("KEY-ADMIN"), _ctx("KEY-PLAIN")
		rest._with_idempotency(admin, self.key, {"a": 1}, self._runner(calls, "KEY-ADMIN"))
		self._evict(admin)
		self.assertIsNone(rest.run_api.find_call_for_key("Administrator", self.key, "KEY-PLAIN"))
		self.assertIsNone(rest.run_api.find_call_for_key("Administrator", self.key, None))
		self.assertIsNotNone(rest.run_api.find_call_for_key("Administrator", self.key, "KEY-ADMIN"))
		# a different body on the other credential is a fresh run, not a 409 and not a replay
		take_response_headers()
		fresh = rest._with_idempotency(plain, self.key, {"a": 2}, self._runner(calls, "KEY-PLAIN"))
		self.assertEqual(take_response_headers(), {})
		self.assertNotIn("idempotent_replay", fresh)
		self.assertEqual(len(calls), 2)


class TestReplayStripsAdminFields(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.key = f"idem-{uuid.uuid4().hex}"

	def tearDown(self):
		frappe.db.delete("Decision Call", {"idempotency_key": self.key})

	def _fn(self):
		def fn():
			call = frappe.get_doc({
				"doctype": "Decision Call", "call_id": f"idem-{uuid.uuid4().hex}",
				"status": "success", "surface": "API",
			}).insert(ignore_permissions=True)
			rest.run_api.stamp_call(call.name, idempotency_key=self.key, api_key="key-1")
			response = dict.fromkeys(_live_response_keys())
			response["answers"] = {"q": {"question_id": "q", "value": 1, "backend_metadata": {"raw": "x"}}}
			return {"status": "success", "decision_call": call.name, "fallback_action": None, "response": response}

		return fn

	def test_replay_uses_current_scope(self):
		admin = RequestContext(
			user="Administrator", auth_mode=AuthMode.API_KEY,
			credential_scopes=["decisions:run", "decisions:admin"], credential_id="key-1",
		)
		low = RequestContext(
			user="Administrator", auth_mode=AuthMode.API_KEY,
			credential_scopes=["decisions:run"], credential_id="key-1",
		)
		first = rest._with_idempotency(admin, self.key, {"p": 1}, self._fn())
		self.assertIn("backend_metadata", first["response"]["answers"]["q"])
		replay = rest._with_idempotency(low, self.key, {"p": 1}, self._fn())
		self.assertNotIn("backend_metadata", replay["response"]["answers"]["q"])
		again = rest._with_idempotency(admin, self.key, {"p": 1}, self._fn())
		self.assertIn("backend_metadata", again["response"]["answers"]["q"])
