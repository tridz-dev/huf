"""Tests for `stash://` secret references in declarative config (and the configurable stash rate limit).

The pure classes need no site; `TestStashRefsLive` needs a bench site.
"""

import json
from datetime import timedelta

import frappe
import pytest
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from huf.ai import secrets as stash
from huf.api.v1.config import engine, options, schemas, secret_refs
from huf.api.v1.config.errors import SecretRefError
from huf.api.v1.errors import ValidationError

SECRET = "tok-9f2a7c1d-not-a-real-secret"


def _m(kind, name, spec=None):
	return {"apiVersion": "huf.dev/v1", "kind": kind, "metadata": {"name": name}, "spec": spec or {}}


def _mcp(ref=None, name="cfgs-mcp", **spec):
	body = {"server_url": "https://example.com/mcp", "auth_type": "bearer_token", **spec}
	if ref:
		body["auth"] = {"secretRef": ref}
	return _m("McpServer", name, body)


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


class TestParse:
	def test_stash_and_site_refs(self):
		ref = secret_refs.parse("x", "stash://SS-0042")
		assert (ref.scheme, ref.ident, ref.field, ref.is_stash, ref.display) == (
			"stash", "SS-0042", None, True, "<from stash>"
		)
		ref = secret_refs.parse("x", "stash://SS-0042#access_token")
		assert ref.field == "access_token"
		site = secret_refs.parse("x", "huf_token")
		assert (site.scheme, site.display) == ("site", "huf_token")

	@pytest.mark.parametrize(
		"value",
		["", "  ", 5, "stash://", "stash://a b", "stash://a#", "stash://a#b#c", "vault://x", "https://x/y", "db_password"],
	)
	def test_rejects_bad_refs(self, value):
		with pytest.raises(ValidationError):
			secret_refs.parse("x", value)

	def test_site_prefix_rule_can_be_deferred(self):
		assert secret_refs.parse("x", "k", check_site_prefix=False).ident == "k"
		with pytest.raises(ValidationError, match="not supported"):
			secret_refs.parse("x", "vault://k", check_site_prefix=False)

	def test_validation_rejects_bad_scheme_before_any_database_access(self):
		with pytest.raises(ValidationError, match="not supported"):
			engine.validate_manifests(_parse(_mcp("vault://x")))
		engine.validate_manifests(_parse(_mcp("stash://SS-0001")))


class TestStashRefsLive(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.local.conf["huf_cfgs_site_secret"] = "site-secret-value"
		self._made = []
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.conf.pop("huf_cfgs_site_secret", None)
		frappe.local.conf.pop(stash.RATE_LIMIT_CONF, None)
		frappe.local.conf.pop(stash.USER_RATE_LIMITS_CONF, None)
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for doctype, names in (("MCP Server", ["cfgs-mcp", "cfgs-mcp2"]), ("Agent", ["cfgs-agent"])):
			for name in names:
				if frappe.db.exists(doctype, name):
					frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "cfgs-%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		for name in self._made:
			if frappe.db.exists("Huf Secret Stash", name):
				frappe.delete_doc("Huf Secret Stash", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _stash(self, values=None):
		ref = stash.stash_secret(values or {"token": SECRET}, "config test")["credentials_ref"]
		self._made.append(ref)
		return f"stash://{ref}"

	def _plan(self, *manifests):
		return engine.plan(_parse(*manifests))

	def _apply(self, *manifests, **kw):
		return engine.apply(_parse(*manifests), **kw)

	def _password(self):
		return frappe.get_doc("MCP Server", "cfgs-mcp").get_password("auth_header_value")

	# --- plan -------------------------------------------------------------------

	def test_plan_shows_a_placeholder_and_consumes_nothing(self):
		ref = self._stash()
		plan = self._plan(_mcp(ref))
		assert plan["ok"] and plan["items"][0]["action"] == "create"
		assert {"field": "auth.secretRef", "from": None, "to": "<from stash>"} in plan["items"][0]["changes"]
		text = json.dumps(plan)
		assert SECRET not in text and ref not in text
		assert stash.inspect_stash(ref.removeprefix("stash://"))["state"] == "ok"

	def test_unknown_expired_consumed_and_foreign_refs_are_coded_plan_errors(self):
		def code_for(ref):
			item = self._plan(_mcp(ref))["items"][0]
			assert item["action"] == "error"
			return item["error"]["code"]

		assert code_for("stash://SS-9999999") == "secret_ref_unknown"
		expired = self._stash()
		frappe.db.set_value("Huf Secret Stash", expired.removeprefix("stash://"), "expires_at",
			now_datetime() - timedelta(minutes=1))
		assert code_for(expired) == "secret_ref_expired"
		used = self._stash()
		stash.resolve_and_consume(used.removeprefix("stash://"))
		assert code_for(used) == "secret_ref_consumed"
		mine = self._stash()
		email = "cfgs-other@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Other", "send_welcome_email": 0,
				"roles": [{"role": "System Manager"}]}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"),
				frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.set_user(email)
		assert code_for(mine) == "secret_ref_forbidden"

	def test_multi_field_stash_needs_a_field_name(self):
		ref = self._stash({"token": SECRET, "other": "x" * 12})
		assert self._plan(_mcp(ref))["items"][0]["error"]["code"] == "secret_ref_field_required"
		assert self._plan(_mcp(ref + "#nope"))["items"][0]["error"]["code"] == "secret_ref_field_missing"
		assert self._plan(_mcp(ref + "#token"))["ok"]

	# --- apply ------------------------------------------------------------------

	def test_apply_consumes_once_and_writes_the_password_field(self):
		ref = self._stash()
		res = self._apply(_mcp(ref))
		assert res["applied"] and SECRET not in json.dumps(res)
		assert self._password() == SECRET
		assert stash.inspect_stash(ref.removeprefix("stash://"))["state"] == "consumed"
		assert not frappe.db.exists("Huf Secret Stash Field", {"parent": ref.removeprefix("stash://")})

	def test_second_apply_with_the_spent_ref_is_a_noop(self):
		ref = self._stash()
		self._apply(_mcp(ref))
		again = self._apply(_mcp(ref))
		assert again["applied"] and again["summary"]["noop"] == 1 and again["items"][0]["status"] == "unchanged"
		assert self._password() == SECRET

	def test_other_change_with_the_spent_ref_keeps_the_stored_secret(self):
		ref = self._stash()
		self._apply(_mcp(ref))
		res = self._apply(_mcp(ref, description="changed"))
		assert res["applied"] and res["summary"]["update"] == 1
		assert res["items"][0]["changes"] == [{"field": "description", "from": None, "to": "changed"}]
		assert self._password() == SECRET

	def test_manifest_without_a_ref_keeps_the_stored_secret(self):
		self._apply(_mcp(self._stash()))
		res = self._apply(_mcp(None, description="no ref"))
		assert res["applied"] and self._password() == SECRET

	def test_a_new_ref_rotates_the_secret(self):
		self._apply(_mcp(self._stash()))
		fresh = self._stash({"token": "rotated-value-123"})
		plan = self._plan(_mcp(fresh))
		assert plan["summary"]["update"] == 1 and plan["items"][0]["changes"][0]["to"] == "<from stash>"
		assert self._apply(_mcp(fresh))["applied"]
		assert self._password() == "rotated-value-123"

	def test_a_spent_ref_cannot_create_another_resource(self):
		ref = self._stash()
		self._apply(_mcp(ref))
		other = self._plan(_mcp(ref, name="cfgs-mcp2"))["items"][0]
		assert other["action"] == "error" and other["error"]["code"] == "secret_ref_consumed"

	def test_field_fragment_picks_one_value(self):
		ref = self._stash({"token": SECRET, "other": "not-this-one-123"})
		assert self._apply(_mcp(ref + "#token"))["applied"] and self._password() == SECRET

	def test_failed_atomic_apply_gives_the_stash_back(self):
		ref = self._stash()
		bad = _m("Agent", "cfgs-agent", {"provider": "No Such Provider"})
		res = self._apply(_mcp(ref), bad, atomic=True)
		assert res["applied"] is False and not frappe.db.exists("MCP Server", "cfgs-mcp")
		assert stash.inspect_stash(ref.removeprefix("stash://"))["state"] == "ok"
		assert self._apply(_mcp(ref))["applied"] and self._password() == SECRET

	def test_site_config_refs_still_work_and_are_reusable(self):
		res = self._apply(_mcp("huf_cfgs_site_secret"))
		assert res["applied"] and self._password() == "site-secret-value"
		assert {"field": "auth.secretRef", "from": None, "to": "huf_cfgs_site_secret"} in res["items"][0]["changes"]

	def test_ledger_keeps_a_fingerprint_not_the_reference(self):
		ref = self._stash()
		self._apply(_mcp(ref))
		fingerprint = frappe.db.get_value("Huf Config Resource", "McpServer-cfgs-mcp", "secret_hash")
		assert fingerprint and ref not in fingerprint and SECRET not in fingerprint

	def test_bundle_revision_stores_the_reference_not_the_secret(self):
		ref = self._stash()
		parsed = _parse(_mcp(ref))
		res = engine.apply(parsed, opts=options.PlanOptions(bundle="cfgs/b"))
		try:
			from huf.api.v1.config import revisions

			assert SECRET not in json.dumps(revisions.get_revision("cfgs/b", res["revision"]), default=str)
		finally:
			for name in frappe.get_all("Huf Config Revision", filters={"bundle": "cfgs/b"}, pluck="name"):
				frappe.delete_doc("Huf Config Revision", name, force=True, ignore_permissions=True)
			frappe.db.commit()

	# --- stash rate limit -----------------------------------------------------------

	def test_rate_limit_defaults_and_site_config(self):
		assert stash.stash_rate_limit("anyone@example.com") == stash.STASH_RATE_LIMIT_PER_HOUR
		frappe.local.conf[stash.RATE_LIMIT_CONF] = 500
		assert stash.stash_rate_limit("anyone@example.com") == 500
		frappe.local.conf[stash.USER_RATE_LIMITS_CONF] = {"svc@example.com": 5000}
		assert stash.stash_rate_limit("svc@example.com") == 5000
		assert stash.stash_rate_limit("anyone@example.com") == 500
		for bad in (0, -1, "9", True, None):
			frappe.local.conf[stash.RATE_LIMIT_CONF] = bad
			frappe.local.conf[stash.USER_RATE_LIMITS_CONF] = {"svc@example.com": bad}
			assert stash.stash_rate_limit("svc@example.com") == stash.STASH_RATE_LIMIT_PER_HOUR

	def test_rate_limit_is_enforced_at_the_configured_value(self):
		used = frappe.db.count("Huf Secret Stash", {"owner": "Administrator", "creation": [">", now_datetime() - timedelta(hours=1)]})
		frappe.local.conf[stash.USER_RATE_LIMITS_CONF] = {"Administrator": used + 1}
		self._stash()
		with pytest.raises(frappe.TooManyRequestsError):
			self._stash()
		frappe.local.conf[stash.USER_RATE_LIMITS_CONF] = {"Administrator": used + 2}
		self._stash()

	def test_secret_ref_error_carries_its_code(self):
		err = SecretRefError("m", code="secret_ref_expired")
		assert err.code == "secret_ref_expired" and str(err) == "m"
