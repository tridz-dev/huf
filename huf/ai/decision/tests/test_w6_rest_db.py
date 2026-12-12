"""DB-backed REST regressions (B5 versions serialization, B4 dates, find_replay credential).

Needs a site with the Decision Runtime installed; set ``HUF_TEST_SITE`` (defaults to
``drint1.localhost``) and run from the bench ``sites`` directory. Skips when no site connects.
"""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

import frappe

from huf.api.v1.endpoints import decisions as rest

SITE = os.environ.get("HUF_TEST_SITE", "drint1.localhost")


class TestRestOnSite(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		try:
			frappe.init(SITE)
			frappe.connect()
			frappe.set_user("Administrator")
			if not frappe.db.exists("DocType", "Decision Policy Version"):
				raise RuntimeError("decision runtime not installed")
		except Exception as exc:
			raise unittest.SkipTest(f"no site for DB-backed tests: {exc}")

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()
		frappe.destroy()

	def _context(self):
		from huf.api.v1.context import AuthMode, RequestContext

		return RequestContext(user="Administrator", auth_mode=AuthMode.SESSION) if "auth_mode" in RequestContext.__dataclass_fields__ else None

	def test_versions_payload_is_json_serializable(self):
		row = frappe.db.get_value("Decision Policy Version", {"status": ["in", ["Published", "Retired"]]}, "policy")
		if not row:
			self.skipTest("no published policy version on the site")
		with patch.object(rest, "authorize"), patch.object(
			rest, "_exposed_policy", return_value=frappe._dict(current_version=None)
		):
			payload = rest.handle_list_policy_versions(self._context(), policy_name=row)
		json.dumps(payload)  # raised TypeError (datetime) before the fix
		self.assertTrue(payload["items"])
		self.assertIsInstance(payload["items"][0]["published_at"], (str, type(None)))

	def test_stats_rejects_a_malformed_date_with_422(self):
		with patch.object(rest, "authorize"), patch.object(rest, "_exposed_policy"), patch.dict(
			frappe.local.form_dict, {"policy": "p", "from_date": "zzz"}, clear=True
		):
			with self.assertRaises(rest.InvalidRequestError):
				rest.handle_stats(self._context())

	def test_find_replay_is_scoped_to_the_credential(self):
		from huf.ai.decision.api import run as run_api

		call = frappe.db.get_value("Decision Call", {"idempotency_key": ["is", "set"]}, ["name", "owner", "idempotency_key", "api_key"], as_dict=True)
		if not call:
			self.skipTest("no keyed call on the site")
		self.assertIsNotNone(run_api.find_replay(call.owner, call.idempotency_key, call.api_key or None))
		self.assertIsNone(run_api.find_replay(call.owner, call.idempotency_key, "no-such-credential"))


if __name__ == "__main__":
	unittest.main()
