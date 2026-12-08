"""Decision Runtime REST v1: access, validation, idempotency, compat translation (mock based)."""

import ast
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import frappe

from huf.api.v1.errors import RateLimitError
from huf.api.v1.responses import take_response_headers
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import decisions as rest
from huf.api.v1.endpoints import decisions_compat as compat

SCHEMAS = Path(__file__).parents[1] / "schemas" / "decision"


def ctx(scopes, user="key@example.com", mode=AuthMode.API_KEY):
	return RequestContext(user=user, auth_mode=mode, credential_scopes=scopes, credential_id="KEY-1")


def caps(*granted):
	return mock.patch.object(
		rest, "rest_has_access",
		side_effect=lambda scopes, user, scope: scope in granted and (scopes is None or scope in scopes),
	)


class FakeCache:
	def __init__(self):
		self.data = {}

	def lock(self, name, timeout=None, blocking_timeout=None):
		return mock.MagicMock(**{"acquire.return_value": True})

	def get_value(self, key):
		return self.data.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.data[key] = value


class TestAccess(unittest.TestCase):
	def test_missing_scope_is_scope_missing(self):
		with caps("decisions:run"), self.assertRaises(rest.ScopeMissingError) as err:
			rest.authorize(ctx(["decisions:read"]), "decisions:run")
		self.assertEqual((err.exception.status_code, err.exception.code), (403, "scope_missing"))

	def test_scope_without_capability_is_denied(self):
		with caps(), self.assertRaises(rest.AuthorizationError):
			rest.authorize(ctx(["decisions:run"]), "decisions:run")

	def test_session_needs_only_capability(self):
		with caps("decisions:run"):
			rest.authorize(ctx(None, mode=AuthMode.SESSION), "decisions:run")

	def test_admin_needs_scope_and_capability(self):
		with caps("decisions:admin"):
			self.assertTrue(rest.has_admin(ctx(["decisions:admin"])))
			self.assertFalse(rest.has_admin(ctx(["decisions:run"])))

	def test_kill_switch_503(self):
		with mock.patch.object(rest.service, "is_runtime_enabled", return_value=False):
			with self.assertRaises(rest.DecisionRuntimeDisabledError) as err:
				rest.require_runtime_enabled()
		self.assertEqual((err.exception.status_code, err.exception.code), (503, "decision_runtime_disabled"))

	def test_api_access_flag_enforced(self):
		row = frappe._dict(name="p", enabled=1, allow_api_access=0, current_version="v1")
		db = mock.MagicMock()
		with mock.patch.object(rest.frappe, "db", db):
			db.exists.return_value = True
			db.get_value.return_value = row
			with self.assertRaises(rest.ApiAccessDeniedError) as err:
				rest._exposed_policy("p")
			self.assertEqual((err.exception.status_code, err.exception.code), (403, "api_access_denied"))
			db.exists.return_value = False
			with self.assertRaises(rest.PolicyNotFoundError):
				rest._exposed_policy("missing")


class TestRunRequest(unittest.TestCase):
	def test_policy_or_questions_exactly_one(self):
		for body in ({}, {"policy": "p", "questions": [{"id": "q"}], "deployment": "d"}):
			with self.assertRaises(rest.InvalidRequestError):
				rest.parse_run_request(body)

	def test_unknown_field_and_adhoc_without_deployment(self):
		with self.assertRaises(rest.InvalidRequestError):
			rest.parse_run_request({"policy": "p", "bogus": 1})
		with self.assertRaises(rest.InvalidRequestError):
			rest.parse_run_request({"questions": [{"id": "q"}]})

	def test_valid_request_normalized(self):
		parsed = rest.parse_run_request({"policy": "p", "state": {"a": 1}, "candidates": [{"id": "x"}]})
		self.assertEqual(parsed["candidates"], [{"id": "x", "description": ""}])

	def test_adhoc_requires_admin_scope(self):
		body = {"questions": [{"id": "q", "kind": "judge", "instructions": "i"}], "deployment": "d"}
		with caps("decisions:run"), mock.patch.object(rest, "request_body", return_value=body):
			with self.assertRaises(rest.ScopeMissingError):
				rest.handle_run_decision(ctx(["decisions:run"]))

	def test_request_schema_accepts_valid_and_rejects_unknown(self):
		jsonschema = __import__("jsonschema")
		schema = json.loads((SCHEMAS / "decision-run-request.v1.json").read_text())
		jsonschema.validate({"policy": "p", "state": "text"}, schema)
		with self.assertRaises(jsonschema.ValidationError):
			jsonschema.validate({"policy": "p", "bogus": 1}, schema)


class TestIdempotency(unittest.TestCase):
	def setUp(self):
		take_response_headers()
		self.cache = FakeCache()
		self.lock = mock.MagicMock()
		patches = [
			mock.patch.object(rest.frappe, "cache", self.cache),
			mock.patch.object(rest.run_api, "find_call_for_key", return_value=None),
			mock.patch.object(rest.run_api, "stamp_call"),
			mock.patch.object(rest, "has_admin", return_value=True),
		]
		for patch in patches:
			patch.start()
			self.addCleanup(patch.stop)

	def test_replay_returns_stored_response_and_conflict_on_other_body(self):
		calls = []
		fn = lambda: calls.append(1) or {"status": "success", "decision_call": "DC-1"}
		first = rest._with_idempotency(ctx([]), "k1", {"policy": "p"}, fn)
		replay = rest._with_idempotency(ctx([]), "k1", {"policy": "p"}, fn)
		self.assertEqual(len(calls), 1)
		self.assertNotIn("idempotent_replay", replay)
		self.assertEqual(replay, first)
		self.assertEqual(take_response_headers(), {"Idempotent-Replayed": "true"})
		with self.assertRaises(rest.IdempotencyConflictError) as err:
			rest._with_idempotency(ctx([]), "k1", {"policy": "other"}, fn)
		self.assertEqual((err.exception.status_code, err.exception.code), (409, "idempotency_conflict"))

	def test_keys_are_scoped_per_user(self):
		calls = []
		fn = lambda: calls.append(1) or {"decision_call": "DC"}
		rest._with_idempotency(ctx([], user="a@x"), "k", {}, fn)
		rest._with_idempotency(ctx([], user="b@x"), "k", {}, fn)
		self.assertEqual(len(calls), 2)

	def test_evicted_cache_with_other_body_is_409_not_stub(self):
		prior = {"name": "DC-1", "status": "success", "request_hash": rest._body_hash({"policy": "p"})}
		rebuilt = {"status": "success", "decision_call": "DC-1", "fallback_action": None, "response": {"answers": {}}}
		with mock.patch.object(rest.run_api, "find_call_for_key", return_value=prior), \
			mock.patch.object(rest.run_api, "rebuild_response", return_value=rebuilt):
			with self.assertRaises(rest.IdempotencyConflictError) as err:
				rest._with_idempotency(ctx([]), "k", {"policy": "other"}, lambda: {})
			self.assertEqual((err.exception.status_code, err.exception.code), (409, "idempotency_conflict"))
			take_response_headers()
			same = rest._with_idempotency(ctx([]), "k", {"policy": "p"}, lambda: self.fail("must not rerun"))
		self.assertEqual(same, rebuilt)
		self.assertNotIn("idempotent_replay", same)
		self.assertEqual(take_response_headers(), {"Idempotent-Replayed": "true"})

	def test_evicted_cache_legacy_row_without_hash_is_409(self):
		prior = {"name": "DC-1", "status": "success", "request_hash": None}
		with mock.patch.object(rest.run_api, "find_call_for_key", return_value=prior):
			with self.assertRaises(rest.IdempotencyConflictError):
				rest._with_idempotency(ctx([]), "k", {"policy": "p"}, lambda: {})

	def test_keys_are_scoped_per_credential(self):
		calls = []
		fn = lambda: calls.append(1) or {"decision_call": "DC"}
		admin_key = RequestContext(user="u@x", auth_mode=AuthMode.API_KEY, credential_scopes=["decisions:admin"], credential_id="K-ADMIN")
		plain_key = RequestContext(user="u@x", auth_mode=AuthMode.API_KEY, credential_scopes=[], credential_id="K-PLAIN")
		rest._with_idempotency(admin_key, "k", {}, fn)
		replay = rest._with_idempotency(plain_key, "k", {}, fn)
		self.assertEqual(len(calls), 2)
		self.assertNotIn("idempotent_replay", replay)
		# Another credential of the same user is an independent namespace: no replay header, no 409,
		# even with a different body.
		self.assertEqual(take_response_headers(), {})
		third = RequestContext(user="u@x", auth_mode=AuthMode.API_KEY, credential_scopes=[], credential_id="K-THIRD")
		rest._with_idempotency(third, "k", {"other": 1}, fn)
		self.assertEqual(len(calls), 3)
		self.assertEqual(take_response_headers(), {})

	def test_lookup_uses_credential_and_stamps_hash(self):
		with mock.patch.object(rest.run_api, "find_call_for_key", return_value=None) as find, \
			mock.patch.object(rest.run_api, "stamp_call") as stamp:
			rest._with_idempotency(ctx([]), "k", {"a": 1}, lambda: {"decision_call": "DC-9"})
		find.assert_called_once_with("key@example.com", "k", "KEY-1")
		stamp.assert_called_once_with("DC-9", request_hash=rest._body_hash({"a": 1}))

	def test_lock_not_acquired_is_conflict(self):
		busy = mock.MagicMock(**{"acquire.return_value": False})
		with mock.patch.object(self.cache, "lock", return_value=busy):
			with self.assertRaises(rest.IdempotencyConflictError):
				rest._with_idempotency(ctx([]), "k", {}, lambda: {})

	def test_overlong_key_rejected(self):
		req = SimpleNamespace(headers={"Idempotency-Key": "x" * 201})
		with mock.patch.object(rest.frappe, "request", req), self.assertRaises(rest.InvalidRequestError):
			rest._idempotency_key()


class TestRateLimit(unittest.TestCase):
	def test_429_per_key_and_policy(self):
		db = mock.MagicMock()
		db.get_single_value.return_value = 5
		meta = mock.MagicMock(**{"has_field.return_value": True})
		with mock.patch.object(rest.frappe, "db", db), mock.patch.object(
			rest.frappe, "get_meta", return_value=meta
		), mock.patch(
			"huf.api.v1.router._hit_rate_limit", side_effect=RateLimitError()
		) as hit:
			with self.assertRaises(Exception) as err:
				rest.enforce_rate_limit(ctx([]), "p")
		self.assertEqual(err.exception.status_code, 429)
		self.assertEqual(hit.call_args.args[:2], ("huf-decision-api:KEY-1:p", 5))

	def test_session_not_limited(self):
		rest.enforce_rate_limit(ctx(None, mode=AuthMode.SESSION), "p")


class TestCompat(unittest.TestCase):
	def test_systemone_questions_translate(self):
		q = compat._internal_question("dept", "select", "Which?", {"billing": "Charges"}, "dept")
		self.assertEqual(q["options"], [{"id": "billing", "description": "Charges"}])
		s = compat._internal_question("sc", "score", "Rate", ["bad", "good"], "sc")
		self.assertEqual([o["id"] for o in s["options"]], ["0", "1"])
		s2 = compat._internal_question("score_x", "select", "Pick", ["a", "b"], "score_x")
		self.assertEqual([o["id"] for o in s2["options"]], ["a", "b"])

	def _result(self, kind, value):
		return {"decision_call": "DC-9", "status": "success",
			"response": {"answers": {"q": {"kind": kind, "value": value, "confidence": 0.9, "probabilities": None}},
				"usage": {"input_tokens": 3, "output_tokens": 1}}}

	def _call(self, handler, body, result):
		with mock.patch.object(compat, "_require_compat", return_value=body), mock.patch.object(
			compat, "_run", return_value=result
		):
			return handler(ctx(["decisions:run", "decisions:admin"]))

	def test_systemone_roundtrip_matches_response_schema(self):
		body = {"model": "m", "state": "s", "questions": {"q": {"type": "score", "instructions": "r", "criteria": ["a", "b"]}}}
		out = self._call(compat.handle_systemone, body, self._result("score", "1"))
		self.assertEqual(out["answers"]["q"]["score"], 1)
		jsonschema = __import__("jsonschema")
		jsonschema.validate(out, json.loads((SCHEMAS / "systemone-response.v1.json").read_text()))
		jsonschema.validate(body, json.loads((SCHEMAS / "systemone-request.v1.json").read_text()))

	def test_openai_roundtrip_and_box_rejected(self):
		body = {"model": "m", "input": "x", "questions": [{"id": "q", "type": "predicate", "question": "ok?"}]}
		out = self._call(compat.handle_openai_decisions, body, self._result("judge", 1.0))
		self.assertEqual(out["answers"][0]["type"], "predicate")
		jsonschema = __import__("jsonschema")
		jsonschema.validate(out, json.loads((SCHEMAS / "openai-decisions-response.v1.json").read_text()))
		bad = {"model": "m", "input": "x", "questions": [{"type": "box", "question": "?"}]}
		with self.assertRaises(rest.InvalidRequestError):
			self._call(compat.handle_openai_decisions, bad, {})

	def test_compat_disabled_is_404_and_needs_admin(self):
		db = mock.MagicMock()
		meta = mock.MagicMock(**{"has_field.return_value": True})
		with caps("decisions:run", "decisions:admin"), mock.patch.object(compat.frappe, "db", db), mock.patch.object(
			compat.frappe, "get_meta", return_value=meta
		):
			db.get_single_value.return_value = 0
			with self.assertRaises(Exception) as err:
				compat._require_compat(ctx(["decisions:run", "decisions:admin"]))
			self.assertEqual(err.exception.status_code, 404)
		with caps("decisions:run"), self.assertRaises(rest.ScopeMissingError):
			compat._require_compat(ctx(["decisions:run"]))


class TestAgentSettingFallback(unittest.TestCase):
	def test_missing_settings_field_reads_as_none_without_querying(self):
		db = mock.MagicMock()
		meta = mock.MagicMock(**{"has_field.return_value": False})
		with mock.patch.object(rest.frappe, "db", db), mock.patch.object(rest.frappe, "get_meta", return_value=meta):
			self.assertIsNone(rest.agent_setting("decision_compat_api_enabled"))
		db.get_single_value.assert_not_called()


class TestWhitelistedFunctionsRequireCapability(unittest.TestCase):
	def test_every_whitelisted_decision_api_function_checks_capability_first(self):
		api_dir = Path(rest.run_api.__file__).parent
		missing = []
		for path in api_dir.glob("*.py"):
			for node in ast.parse(path.read_text()).body:
				if not isinstance(node, ast.FunctionDef) or not any("whitelist" in ast.unparse(d) for d in node.decorator_list):
					continue
				body = [n for n in node.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
				first = ast.unparse(body[0]) if body else ""
				if "require_capability" not in first and "require_capability" not in ast.unparse(node):
					missing.append(f"{path.name}:{node.name}")
		self.assertEqual(missing, [], "whitelisted functions without require_capability")


class TestTenantScoping(unittest.TestCase):
	def _form(self, **kw):
		return mock.patch.object(rest.frappe.local, "form_dict", frappe._dict(kw), create=True)

	def test_stats_scoped_to_caller_unless_admin(self):
		with caps("decisions:read"), self._form(policy="P"), \
			mock.patch.object(rest, "_exposed_policy"), mock.patch.object(rest, "_resolve_version", return_value=None), \
			mock.patch.object(rest.eval_mod, "get_policy_metrics", return_value={}) as metrics:
			rest.handle_stats(ctx(["decisions:read"]))
		self.assertEqual(metrics.call_args.kwargs["owner_user"], "key@example.com")
		with caps("decisions:read", "decisions:admin"), self._form(policy="P"), \
			mock.patch.object(rest, "_exposed_policy"), mock.patch.object(rest, "_resolve_version", return_value=None), \
			mock.patch.object(rest.eval_mod, "get_policy_metrics", return_value={}) as metrics:
			rest.handle_stats(ctx(["decisions:read", "decisions:admin"]))
		self.assertIsNone(metrics.call_args.kwargs["owner_user"])

	def _eval(self, owner, scopes, granted):
		with caps(*granted), mock.patch.object(rest.frappe.db, "get_value", return_value=owner), \
			mock.patch.object(rest.eval_mod, "get_eval_run", return_value={"status": "Done"}):
			return rest.handle_get_eval_run(ctx(scopes), "RUN-1")

	def test_eval_run_owner_can_read(self):
		out = self._eval("key@example.com", ["decisions:evaluate"], ["decisions:evaluate", "decisions:run"])
		self.assertEqual(out["eval_run"], "RUN-1")

	def test_eval_run_other_owner_is_404(self):
		with self.assertRaises(rest.NotFoundError):
			self._eval("other@example.com", ["decisions:evaluate"], ["decisions:evaluate", "decisions:run"])

	def test_eval_run_admin_can_read_any(self):
		scopes = ["decisions:evaluate", "decisions:admin"]
		out = self._eval("other@example.com", scopes, ["decisions:evaluate", "decisions:run", "decisions:admin"])
		self.assertEqual(out["status"], "Done")

	def test_eval_run_missing_is_404(self):
		with self.assertRaises(rest.NotFoundError):
			self._eval(None, ["decisions:evaluate"], ["decisions:evaluate", "decisions:run"])
