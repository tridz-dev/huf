"""DB-backed checks for REST idempotency: body hash survives cache eviction, scoped per credential."""

import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import decisions as rest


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
			return {"status": "success", "decision_call": call.name, "fallback_action": None, "response": {"answers": {}}}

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
		self.assertTrue(replay["idempotent_replay"])
		self.assertEqual(set(replay), set(first) | {"idempotent_replay"})

	def test_other_credential_does_not_replay(self):
		calls = []
		admin, plain = _ctx("KEY-ADMIN"), _ctx("KEY-PLAIN")
		rest._with_idempotency(admin, self.key, {"a": 1}, self._runner(calls, "KEY-ADMIN"))
		self._evict(admin)
		self.assertIsNone(rest.run_api.find_call_for_key("Administrator", self.key, "KEY-PLAIN"))
		self.assertIsNone(rest.run_api.find_call_for_key("Administrator", self.key, None))
		self.assertIsNotNone(rest.run_api.find_call_for_key("Administrator", self.key, "KEY-ADMIN"))
		fresh = rest._with_idempotency(plain, self.key, {"a": 1}, self._runner(calls, "KEY-PLAIN"))
		self.assertNotIn("idempotent_replay", fresh)
		self.assertEqual(len(calls), 2)
