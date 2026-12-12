"""Every Decision REST read route returns JSON-serializable data that matches its schema."""

from __future__ import annotations

import datetime
import decimal
import json
from pathlib import Path

import frappe

from huf.ai.decision.api import read as read_api
from huf.ai.decision.tests.test_api import DecisionAPITestBase
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import decisions as rest
from frappe.tests.utils import FrappeTestCase

SCHEMAS = Path(__file__).parents[1] / "schemas" / "decision"
ALL_SCOPES = ["decisions:read", "decisions:run", "decisions:admin", "decisions:evaluate"]


class TestJsonable(FrappeTestCase):
	def test_non_json_types_become_json_types(self):
		raw = {
			"dt": datetime.datetime(2026, 1, 2, 3, 4, 5),
			"aware": datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc),
			"d": datetime.date(2026, 1, 2),
			"t": datetime.time(1, 2),
			"td": datetime.timedelta(seconds=90),
			"dec": decimal.Decimal("1.5"),
			"whole": decimal.Decimal("2"),
			"b": b"abc",
			"s": {3, 1, 2},
			"nan": float("nan"),
			"nested": [{"x": datetime.datetime(2026, 1, 1)}],
		}
		out = read_api.jsonable(raw)
		json.dumps(out)
		self.assertTrue(out["dt"].endswith("+00:00"))
		self.assertEqual(out["aware"], "2026-01-02T03:04:05+00:00")
		self.assertEqual((out["dec"], out["whole"], out["b"], out["s"]), (1.5, 2, "abc", [1, 2, 3]))
		self.assertIsNone(out["nan"])


class TestSiteTimezoneDatetimes(FrappeTestCase):
	"""Naive DB datetimes are site-local; REST/Desk responses carry them as UTC with an offset."""

	def _with_tz(self, name):
		from unittest import mock

		return mock.patch("frappe.utils.get_system_timezone", return_value=name)

	def test_naive_ist_is_converted_to_utc(self):
		with self._with_tz("Asia/Kolkata"):
			self.assertEqual(read_api.to_utc_iso(datetime.datetime(2026, 1, 2, 5, 30)), "2026-01-02T00:00:00+00:00")
			self.assertEqual(read_api.to_utc_iso("2026-01-02 05:30:00.500000"), "2026-01-02T00:00:00.500000+00:00")
			self.assertEqual(
				read_api.jsonable({"creation": datetime.datetime(2026, 1, 2, 5, 30)})["creation"],
				"2026-01-02T00:00:00+00:00",
			)

	def test_aware_values_and_empty(self):
		with self._with_tz("Asia/Kolkata"):
			aware = datetime.datetime(2026, 1, 2, 3, 4, tzinfo=datetime.timezone.utc)
			self.assertEqual(read_api.to_utc_iso(aware), "2026-01-02T03:04:00+00:00")
			self.assertIsNone(read_api.to_utc_iso(None))
			self.assertIsNone(read_api.to_utc_iso(""))

	def test_call_creation_and_started_at_agree_under_ist(self):
		with self._with_tz("Asia/Kolkata"):
			row = {
				"creation": datetime.datetime(2026, 1, 2, 5, 30, 1),
				"started_at": datetime.datetime(2026, 1, 2, 5, 30, 0),
				"modified": "2026-01-02 05:30:02",
			}
			out = read_api.normalize_datetimes(row)
			self.assertEqual(out["creation"], "2026-01-02T00:00:01+00:00")
			self.assertEqual(out["started_at"], "2026-01-02T00:00:00+00:00")
			self.assertEqual(out["modified"], "2026-01-02T00:00:02+00:00")


	def test_persisted_started_at_is_site_local(self):
		from unittest import mock

		from huf.ai.decision import persistence

		site_now = datetime.datetime(2026, 1, 2, 5, 30, 0)
		call = mock.Mock(latency_ms=1000)
		with mock.patch("frappe.utils.now_datetime", return_value=site_now):
			self.assertEqual(persistence._started_at(call), "2026-01-02 05:29:59.000000")


class TestDistribution(FrappeTestCase):
	def test_persisted_select_answer_yields_its_distribution(self):
		from huf.ai.decision.persistence import _json
		from huf.ai.decision.types import DecisionAnswer, QuestionKind

		answers = {"pick": DecisionAnswer("pick", QuestionKind.SELECT, "a", {"a": 0.7, "b": 0.3}, 0.7)}
		parsed = read_api._stored_answers(_json(answers))
		self.assertEqual(parsed[0]["probabilities"], {"a": 0.7, "b": 0.3})
		self.assertEqual(read_api._distribution(None, parsed), {"a": 0.7, "b": 0.3})
		self.assertEqual(read_api._distribution('{"x": 1.0}', parsed), {"x": 1.0})


class TestDecisionRoutesJsonSafe(DecisionAPITestBase):
	def setUp(self):
		super().setUp()
		frappe.set_user(self.admin_user)
		self.context = RequestContext(
			user=self.admin_user, auth_mode=AuthMode.API_KEY, credential_scopes=ALL_SCOPES, credential_id="K"
		)

	def _call(self, handler, **params):
		frappe.local.form_dict = frappe._dict(params.pop("form", {}))
		out = handler(self.context, **params)
		json.dumps(out)  # the v1 router serializes with plain json.dumps
		return out

	def test_calls_list_and_detail_with_and_without_started_at(self):
		first = self._run_a_call(user=self.admin_user)["decision_call"]
		second = self._run_a_call(user=self.admin_user)["decision_call"]
		frappe.db.set_value("Decision Call", second, "started_at", None)
		schema = json.loads((SCHEMAS / "decision-call.v1.json").read_text())
		jsonschema = __import__("jsonschema")

		listing = self._call(rest.handle_list_calls, form={"policy": self.policy.name, "limit": "100"})
		names = {row["name"] for row in listing["items"]}
		self.assertTrue({first, second} <= names, (first, second, sorted(names)[:5], len(names)))
		for row in listing["items"]:
			self.assertIsInstance(row["started_at"], (str, type(None)))
		for name in (first, second):
			detail = self._call(rest.handle_get_call, call_id=name)
			self.assertTrue(detail["started_at"])
			jsonschema.validate(detail, schema)
			self.assertIsInstance(detail["started_at"], str)

	def test_answers_persist_whole(self):
		name = self._run_a_call(user=self.admin_user)["decision_call"]
		stored = json.loads(frappe.db.get_value("Decision Call", name, "answer_json") or "{}")
		# Each answer keeps kind/probabilities/confidence, not only its bare value.
		self.assertTrue(stored and all(isinstance(a, dict) and "kind" in a for a in stored.values()), stored)
		json.dumps(read_api.get_decision_call(name))

	def test_every_read_route_serializes(self):
		policy = self.policy.name
		frappe.db.set_value("Decision Policy", policy, "allow_api_access", 1)
		self._run_a_call(user=self.admin_user)
		self._call(rest.handle_list_policies)
		self._call(rest.handle_get_policy, policy_name=policy)
		self._call(rest.handle_list_policy_versions, policy_name=policy)
		self._call(rest.handle_list_models)
		self._call(rest.handle_stats, form={"policy": policy})
		json.dumps(read_api.list_policy_summaries())
		json.dumps(read_api.list_decision_models())

	def test_list_row_matches_detail_for_same_call(self):
		from unittest import mock

		name = self._run_a_call(user=self.admin_user)["decision_call"]
		with mock.patch("frappe.utils.get_system_timezone", return_value="Asia/Kolkata"):
			listing = self._call(rest.handle_list_calls, form={"policy": self.policy.name, "limit": "100"})
			detail = self._call(rest.handle_get_call, call_id=name)
		row = next(r for r in listing["items"] if r["name"] == name)
		self.assertEqual(set(row) - set(detail), set(), "list row has keys the detail lacks")
		for key, value in row.items():
			self.assertEqual(value, detail[key], key)
		self.assertTrue(row["ended_at"], "a finished call carries ended_at")
		self.assertTrue(row["resolved_deployment"] and row["resolved_provider"])

	def test_list_fills_provider_from_chain_like_detail(self):
		names = [self._run_a_call(user=self.admin_user)["decision_call"] for _ in range(3)]
		for n in names:
			frappe.db.set_value("Decision Call", n, {"resolved_deployment": None, "resolved_provider": None})
		listing = self._call(rest.handle_list_calls, form={"policy": self.policy.name, "limit": "100"})
		detail = {n: self._call(rest.handle_get_call, call_id=n) for n in names}
		for row in listing["items"]:
			if row["name"] in detail:
				self.assertEqual(row["resolved_provider"], detail[row["name"]]["resolved_provider"])
				self.assertEqual(row["resolved_deployment"], detail[row["name"]]["resolved_deployment"])

	def test_routes_validate_against_schemas(self):
		jsonschema = __import__("jsonschema")
		policy = self.policy.name
		frappe.db.set_value("Decision Policy", policy, "allow_api_access", 1)
		call = self._run_a_call(user=self.admin_user)["decision_call"]

		def load(name):
			return json.loads((SCHEMAS / name).read_text())

		listing = self._call(rest.handle_list_calls, form={"policy": policy, "limit": "100"})
		for row in listing["items"]:
			jsonschema.validate(row, load("decision-call.v1.json"))
		jsonschema.validate(self._call(rest.handle_get_call, call_id=call), load("decision-call.v1.json"))
		jsonschema.validate(self._call(rest.handle_get_policy, policy_name=policy), load("decision-policy.v1.json"))
		versions = self._call(rest.handle_list_policy_versions, policy_name=policy)["items"]
		self.assertTrue(versions)
		for item in versions:
			jsonschema.validate(item, load("decision-policy-version.v1.json"))
		for item in self._call(rest.handle_list_models)["items"]:
			jsonschema.validate(item, load("decision-model.v1.json"))
