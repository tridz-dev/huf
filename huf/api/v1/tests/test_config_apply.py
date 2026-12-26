"""Tests for declarative config plan/apply (T07-PR6).

Pure classes need no site; `TestConfigApplyLive` needs a bench site.
"""

import json

import frappe
import pytest
from frappe.tests import IntegrationTestCase

from huf.ai.decision.tests._helpers import unthrottled_users
from huf.api.v1 import registry
from huf.api.v1.config import differ, engine, schemas
from huf.api.v1.config.appliers import get_applier, supported_kinds
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import config_apply
from huf.api.v1.errors import AuthorizationError, ValidationError


def _m(kind, name, spec=None):
	return {"apiVersion": "huf.dev/v1", "kind": kind, "metadata": {"name": name}, "spec": spec or {}}


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


class TestRoutes:
	@pytest.mark.parametrize(("path", "op"), [("config/plan", "planConfig"), ("config/apply", "applyConfig")])
	def test_registered_with_scope(self, path, op):
		route, _ = registry.match(path, "POST")
		assert (route.operation_id, route.scope) == (op, "config:apply")
		assert callable(route.resolve_handler())

	@pytest.mark.parametrize("fn", [config_apply.handle_plan, config_apply.handle_apply])
	def test_scope_enforced(self, fn):
		ctx = RequestContext(user="u", auth_mode=AuthMode.API_KEY, credential_scopes=["agents:read"])
		with pytest.raises(AuthorizationError):
			fn(ctx)


class TestParsing:
	def test_json_list_single_and_yaml(self):
		assert len(schemas.parse_request({"manifests": [_m("Skill", "a")]})[0]) == 1
		assert len(schemas.parse_request({"manifest": _m("Skill", "a")})[0]) == 1
		text = "apiVersion: huf.dev/v1\nkind: Skill\nmetadata:\n  name: a\n---\n" + json.dumps(
			_m("Skill", "b")
		)
		ms, _ = schemas.parse_request({"yaml": text})
		assert [m.name for m in ms] == ["a", "b"]

	def test_options_coerced(self):
		_, opts = schemas.parse_request({"manifest": _m("Skill", "a"), "atomic": "true", "dry_run": "0"})
		assert opts == {"atomic": True, "dry_run": False}

	@pytest.mark.parametrize(
		"body",
		[
			{},
			{"manifests": []},
			{"manifests": ["x"]},
			{"manifests": [{**_m("Skill", "a"), "apiVersion": "v2"}]},
			{"manifests": [_m("Skill", "bad/name")]},
			{"manifests": [{**_m("Skill", "a"), "extra": 1}]},
			{"manifests": [_m("Skill", "a"), _m("Skill", "a")]},
			{"yaml": "a: [unclosed"},
			{"manifests": [_m("Skill", "a")] * 101},
		],
	)
	def test_rejects_bad_envelope(self, body):
		with pytest.raises(ValidationError):
			schemas.parse_request(body)


class TestValidation:
	def test_kinds(self):
		assert supported_kinds()[:5] == ["Skill", "McpServer", "KnowledgeSource", "Agent", "WhatsAppGateway"]  # feature kinds follow, in dependency order

	def test_unknown_kind(self):
		with pytest.raises(ValidationError, match="unsupported kind"):
			engine.validate_manifests(_parse(_m("Widget", "a")))

	@pytest.mark.parametrize(
		("kind", "spec", "match"),
		[
			("Agent", {"nope": 1}, "unknown field"),
			("Agent", {"temperature": "hot"}, "must be a number"),
			("Agent", {"agent_modality": "Smell"}, "must be one of"),
			("Agent", {"skills": [{"mode": "Optional"}]}, "skill is required"),
			("Agent", {"skills": [{"skill": "a"}, {"skill": "a"}]}, "more than once"),
			("McpServer", {"auth_header_value": "sk-123"}, "inline credential"),
			("McpServer", {"oauth_client_secret": "x"}, "inline credential"),
			("McpServer", {"auth": {"secretRef": "k"}}, "needs auth_type"),
			("McpServer", {"auth_type": "bearer_token", "auth": {"token": "x"}}, "inline credential"),
			("KnowledgeSource", {"knowledge_type": "pgvector"}, "must be one of"),
			("Skill", {"status": "Error"}, "must be one of"),
		],
	)
	def test_spec_rejected(self, kind, spec, match):
		with pytest.raises(ValidationError, match=match):
			engine.validate_manifests(_parse(_m(kind, "x", spec)))

	def test_valid_specs(self):
		engine.validate_manifests(
			_parse(
				_m("Skill", "s", {"title": "S", "status": "Active"}),
				_m(
					"McpServer",
					"m",
					{"server_url": "https://x", "auth_type": "bearer_token", "auth": {"secretRef": "k"}},
				),
				_m(
					"Agent",
					"a",
					{"temperature": 1, "skills": [{"skill": "s"}], "mcpServers": [{"mcp_server": "m"}]},
				),
			)
		)


class TestDiffer:
	def test_hash_stable_and_sensitive(self):
		a = differ.content_hash("Agent", "a", {"x": 1, "y": 2})
		assert a == differ.content_hash("Agent", "a", {"y": 2, "x": 1})
		assert a != differ.content_hash("Agent", "a", {"x": 2, "y": 2})
		assert a != differ.content_hash("Agent", "b", {"x": 1, "y": 2})

	def test_norm_equivalences(self):
		assert differ.norm(None) == differ.norm("")
		assert differ.norm(True) == differ.norm(1) == differ.norm(1.0)
		assert differ.norm("a") != differ.norm("b")

	def test_diff_scalars(self):
		live = {"a": 1, "b": "x", "c": None}
		assert differ.diff_scalars(live, {"a": 1.0, "b": "x", "c": ""}) == []
		assert differ.diff_scalars(live, {"b": "y"}) == [{"field": "b", "from": "x", "to": "y"}]

	def test_diff_table(self):
		live = [{"skill": "a", "mode": "Optional"}]
		same = [{"skill": "a", "mode": "Optional"}]
		assert differ.diff_table(live, same, "skill", ["skill", "mode"]) is None
		entry = differ.diff_table(live, [{"skill": "a", "mode": "Mandatory"}], "skill", ["skill", "mode"])
		assert entry == {"from": ["a"], "to": ["a"]}


class TestConfigApplyLive(IntegrationTestCase):
	secret_key = "huf_test_cfg_secret"

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.local.conf[self.secret_key] = "super-secret-value"
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.conf.pop(self.secret_key, None)
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for doctype, names in (
			("Agent", ["cfg-agent", "cfg-agent2"]),
			("Skill", ["cfg-skill"]),
			("MCP Server", ["cfg-mcp"]),
			("Knowledge Source", ["cfg-ks"]),
		):
			for name in names:
				if frappe.db.exists(doctype, name):
					frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		for name in frappe.get_all(
			"Huf Config Resource", filters={"resource_name": ["like", "cfg-%"]}, pluck="name"
		):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _bundle(self):
		return [
			_m("Skill", "cfg-skill", {"title": "Cfg Skill", "status": "Active", "description": "d"}),
			_m("KnowledgeSource", "cfg-ks", {"description": "kd", "knowledge_type": "sqlite_fts"}),
			_m(
				"McpServer",
				"cfg-mcp",
				{
					"server_url": "https://example.com/mcp",
					"auth_type": "bearer_token",
					"auth": {"secretRef": self.secret_key},
				},
			),
			_m(
				"Agent",
				"cfg-agent",
				{
					"description": "hello",
					"instructions": "Be helpful.",
					"temperature": 0.5,
					"skills": [{"skill": "cfg-skill", "mode": "Mandatory"}],
					"mcpServers": [{"mcp_server": "cfg-mcp"}],
					"knowledge": [{"knowledge_source": "cfg-ks"}],
				},
			),
		]

	def _apply(self, manifests, **kw):
		return engine.apply(_parse(*manifests), **kw)

	def test_plan_create_then_apply_then_reapply_noop(self):
		plan = engine.plan(_parse(*self._bundle()))
		assert plan["ok"] and plan["summary"]["create"] == 4
		assert [i["kind"] for i in plan["items"]] == ["Skill", "McpServer", "KnowledgeSource", "Agent"]
		assert not frappe.db.exists("Agent", "cfg-agent")  # plan writes nothing

		res = self._apply(self._bundle())
		assert res["applied"] and {i["status"] for i in res["items"]} == {"applied"}
		agent = frappe.get_doc("Agent", "cfg-agent")
		assert agent.description == "hello" and agent.agent_skill[0].mode == "Mandatory"
		assert frappe.db.exists("Huf Config Resource", "Agent-cfg-agent")

		again = self._apply(self._bundle())
		assert again["summary"] == {"create": 0, "update": 0, "noop": 4, "error": 0}
		assert {i["status"] for i in again["items"]} == {"unchanged"}

	def test_update_detects_change_and_drift(self):
		self._apply(self._bundle())
		bundle = self._bundle()
		bundle[3]["spec"]["description"] = "changed"
		res = self._apply(bundle)
		changed = [i for i in res["items"] if i["action"] == "update"]
		assert [i["name"] for i in changed] == ["cfg-agent"]
		assert changed[0]["changes"] == [{"field": "description", "from": "hello", "to": "changed"}]
		# manual drift is detected and repaired
		frappe.db.set_value("Agent", "cfg-agent", "description", "drifted")
		assert self._apply(bundle)["summary"]["update"] == 1
		assert frappe.db.get_value("Agent", "cfg-agent", "description") == "changed"

	def test_dry_run_writes_nothing(self):
		res = self._apply(self._bundle(), dry_run=True)
		assert res["applied"] is False and res["summary"]["create"] == 4
		assert not frappe.db.exists("Skill", "cfg-skill")
		assert not frappe.db.exists("Huf Config Resource", "Skill-cfg-skill")

	def test_secret_never_in_output_but_copied_to_field(self):
		res = self._apply(self._bundle())
		assert "super-secret-value" not in json.dumps(res)
		mcp = frappe.get_doc("MCP Server", "cfg-mcp")
		assert mcp.get_password("auth_header_value") == "super-secret-value"
		# rotating the secretRef target alone is not noisy; changing the manifest hash is drift
		bundle = self._bundle()
		bundle[2]["spec"]["auth"]["secretRef"] = "huf_test_cfg_secret"
		assert self._apply(bundle)["summary"]["update"] == 0

	def test_missing_secret_ref_errors(self):
		bundle = self._bundle()
		bundle[2]["spec"]["auth"]["secretRef"] = "does_not_exist"
		plan = engine.plan(_parse(*bundle))
		assert not plan["ok"]
		item = next(i for i in plan["items"] if i["kind"] == "McpServer")
		assert item["error"]["code"] == "validation_error" and "does_not_exist" in item["error"]["message"]

	def test_core_site_config_key_cannot_be_referenced(self):
		bundle = self._bundle()
		bundle[2]["spec"]["auth"]["secretRef"] = "db_password"
		plan = engine.plan(_parse(*bundle))
		item = next(i for i in plan["items"] if i["kind"] == "McpServer")
		assert item["action"] == "error" and "huf_" in item["error"]["message"]

	def test_missing_reference_errors_in_plan(self):
		plan = engine.plan(_parse(_m("Agent", "cfg-agent", {"skills": [{"skill": "nope-skill"}]})))
		assert plan["items"][0]["action"] == "error"

	def test_atomic_failure_rolls_back_everything(self):
		bundle = self._bundle()
		# bad link passes the plan (field not reference-checked) but fails on insert
		bundle[3]["spec"]["provider"] = "No Such Provider"
		res = self._apply(bundle, atomic=True)
		assert res["applied"] is False
		statuses = {i["kind"]: i["status"] for i in res["items"]}
		assert statuses["Agent"] == "failed" and statuses["Skill"] == "rolled_back"
		assert not frappe.db.exists("Skill", "cfg-skill")
		assert not frappe.db.exists("Huf Config Resource", "Skill-cfg-skill")

	def test_non_atomic_failure_keeps_other_resources(self):
		bundle = self._bundle()
		bundle[3]["spec"]["provider"] = "No Such Provider"
		res = self._apply(bundle)
		assert res["applied"] is False
		assert frappe.db.exists("Skill", "cfg-skill")
		assert not frappe.db.exists("Agent", "cfg-agent")

	def test_atomic_plan_error_applies_nothing(self):
		bundle = self._bundle() + [_m("Agent", "cfg-agent2", {"skills": [{"skill": "missing"}]})]
		res = self._apply(bundle, atomic=True)
		assert res["applied"] is False
		assert not frappe.db.exists("Skill", "cfg-skill")

	@staticmethod
	def _drop_user(email):
		frappe.set_user("Administrator")
		frappe.delete_doc("User", email, force=True, ignore_permissions=True, ignore_missing=True)

	def test_permission_denied_for_unprivileged_user(self):
		email = "cfg-huf-user@example.com"
		if not frappe.db.exists("User", email):
			with unthrottled_users():
				frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": "Cfg", "roles": [{"role": "Huf User"}]}
				).insert(ignore_permissions=True)
			self.addCleanup(self._drop_user, email)
		frappe.set_user(email)
		res = self._apply([_m("Agent", "cfg-agent", {"description": "x"})])
		assert res["items"][0]["action"] == "error"
		assert res["items"][0]["error"]["code"] == "authorization_failed"
		frappe.set_user("Administrator")
		assert not frappe.db.exists("Agent", "cfg-agent")

	def test_endpoint_handlers(self):
		frappe.local.form_dict = frappe._dict(
			manifests=[_m("Skill", "cfg-skill", {"title": "T"})], dry_run=True
		)
		ctx = RequestContext(user="Administrator", auth_mode=AuthMode.SESSION, credential_scopes=None)
		assert config_apply.handle_apply(ctx)["applied"] is False
		assert config_apply.handle_plan(ctx)["summary"]["create"] == 1
