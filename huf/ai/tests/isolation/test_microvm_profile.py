"""Execution Profile validation and dispatch for the microvm provider (needs a bench).

Live microVM execution is not exercised here; the docker CLI-level behaviour is
covered by ``test_microvm_provider``.
"""

import unittest
import uuid

import frappe

from huf.ai.runtime.providers import ProviderError


def _profile(**kw):
	doc = frappe.get_doc(
		{"doctype": "Execution Profile", "profile_name": "mv-" + uuid.uuid4().hex[:8], **kw}
	)
	return doc


class TestMicroVMProfile(unittest.TestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_untrusted_microvm_profile_saves(self):
		doc = _profile(provider="microvm", isolation_tier="Untrusted", provider_config='{"cpu": 2}')
		doc.insert(ignore_permissions=True)
		self.assertEqual(doc.provider, "microvm")

	def test_non_untrusted_tiers_rejected(self):
		for tier in ("Trusted", "Restricted"):
			with self.subTest(tier), self.assertRaises(frappe.ValidationError):
				_profile(provider="microvm", isolation_tier=tier).insert(ignore_permissions=True)

	def test_bad_config_and_network_policy_rejected(self):
		for kw in ({"provider_config": '{"cpu": 0}'}, {"provider_config": '{"network": "bridge"}'}, {"network_policy": "x"}):
			with self.subTest(kw), self.assertRaises(frappe.ValidationError):
				_profile(provider="microvm", isolation_tier="Untrusted", **kw).insert(ignore_permissions=True)

	def test_docker_profile_config_validated(self):
		_profile(provider="docker_local", isolation_tier="Untrusted", provider_config='{"runtime": "runsc"}').insert(
			ignore_permissions=True
		)
		with self.assertRaises(frappe.ValidationError):
			_profile(provider="docker_local", isolation_tier="Untrusted", provider_config='{"runtime": "evil"}').insert(
				ignore_permissions=True
			)

	def test_dispatch_fails_closed_when_disabled(self):
		from huf.ai.tools.code_execution import _run_in_provider

		snap = {"isolation_tier": "Untrusted", "permissions": []}
		with self.assertRaises(ProviderError):  # microvm provider disabled by default
			_run_in_provider("microvm", "c1", "print(1)", snap, {}, [])
		snap["isolation_tier"] = "Restricted"
		with self.assertRaises(ProviderError):
			_run_in_provider("microvm", "c1", "print(1)", snap, {}, [])
