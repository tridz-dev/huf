"""run_decision external-caller gates keyed off the request, not origin_type (pure mocks)."""

from __future__ import annotations

import unittest
from unittest import mock

import frappe

from huf.ai.decision.api import external, run


def _patches(*, header="Bearer token", enabled=False, allow=0):
	return (
		mock.patch.object(run, "require_capability"),
		mock.patch.object(external.frappe, "get_request_header", return_value=header),
		mock.patch.object(run.service, "is_runtime_enabled", return_value=enabled),
		mock.patch.object(external.frappe.db, "get_value", return_value=allow),
		mock.patch.object(run.service, "run_policy") ,
		mock.patch.object(run, "_enforce_external_rate_limit"),
	)


class TestExternalCallerFromRequest(unittest.TestCase):
	def _run(self, patches, **kwargs):
		with patches[0], patches[1], patches[2], patches[3], patches[4] as run_policy, patches[5] as limit:
			try:
				run.run_decision(**kwargs)
			finally:
				self.run_policy = run_policy
				self.limit = limit

	def test_header_with_playground_origin_refused_when_switch_off(self):
		with self.assertRaises(frappe.ValidationError):
			self._run(_patches(enabled=False, allow=1), policy="p", origin_type="Playground")
		self.run_policy.assert_not_called()
		self.limit.assert_not_called()

	def test_header_with_playground_origin_needs_allow_api_access(self):
		with self.assertRaises(frappe.PermissionError):
			self._run(_patches(enabled=True, allow=0), policy="p", origin_type="Playground")
		self.run_policy.assert_not_called()

	def test_header_with_playground_origin_refuses_ad_hoc(self):
		with self.assertRaises(frappe.PermissionError):
			self._run(
				_patches(enabled=True, allow=1),
				definition={"x": 1},
				decision_model="m",
				origin_type="Playground",
			)
		self.run_policy.assert_not_called()

	def test_header_with_junk_origin_is_forced_to_api(self):
		patches = _patches(enabled=True, allow=1)
		with patches[0], patches[1], patches[2], patches[3], patches[4] as run_policy, patches[5]:
			run_policy.side_effect = RuntimeError("stop")
			with self.assertRaises(RuntimeError):
				run.run_decision(policy="p", origin_type="Internal")
		self.assertEqual(run_policy.call_args.kwargs["origin"].origin_type, "API")

	def test_rate_limit_runs_for_external_after_kill_switch_only(self):
		patches = _patches(enabled=True, allow=1)
		with patches[0], patches[1], patches[2], patches[3], patches[4] as run_policy, patches[5] as limit:
			run_policy.side_effect = RuntimeError("stop")
			with self.assertRaises(RuntimeError):
				run.run_decision(policy="p", origin_type="API")
		limit.assert_called_once()

	def test_desk_session_not_external_and_not_rate_limited(self):
		patches = _patches(header="", enabled=False, allow=0)
		with (
			patches[0], patches[1], patches[2], patches[3], patches[4] as run_policy, patches[5] as limit,
			mock.patch.object(run.frappe, "session", mock.Mock(user="u", sid="abc", get=lambda k, d=None: "u")),
			mock.patch.object(external.frappe, "session", mock.Mock(user="u", sid="abc", get=lambda k, d=None: "u")),
			mock.patch.object(external.frappe, "request", None),
		):
			run_policy.side_effect = RuntimeError("stop")
			with self.assertRaises(RuntimeError):
				run.run_decision(policy="p", origin_type="Playground")
		limit.assert_not_called()
		self.assertEqual(run_policy.call_args.kwargs["origin"].origin_type, "Playground")
