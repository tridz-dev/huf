"""Tests for config engine v2: bundles, prune, saved plans, revisions, the permission hook and kind schemas.

The pure classes need no site; `TestConfigBundlesLive` needs a bench site.
"""

import json

import frappe
import pytest
from frappe.tests import IntegrationTestCase

from huf.api.v1 import openapi, registry
from huf.api.v1.config import appliers, engine, kind_schemas, options, revisions, schemas
from huf.api.v1.config.appliers.skill import SkillApplier
from huf.api.v1.config.errors import PlanNotFoundError, PlanStaleError, RevisionConflictError
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.config import handlers as config_bundles
from huf.api.v1.endpoints import config_apply
from huf.api.v1.errors import AuthorizationError, NotFoundError, ValidationError

BUNDLE = "cfgb/prod"


def _m(kind, name, spec=None, bundle=None):
	metadata = {"name": name, **({"bundle": bundle} if bundle else {})}
	return {"apiVersion": "huf.dev/v1", "kind": kind, "metadata": metadata, "spec": spec or {}}


def _skill(name, **spec):
	return _m("Skill", name, {"title": name, "status": "Active", **spec})


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _opts(manifests, **form):
	return options.parse_options(form, manifests)


class TestOptions:
	def test_bundle_from_request_or_metadata(self):
		ms = _parse(_skill("a"))
		assert _opts(ms, bundle="x/y").bundle == "x/y"
		named = _parse(_m("Skill", "a", bundle="t/p"), _m("Skill", "b", bundle="t/p"))
		assert _opts(named).bundle == "t/p"
		assert _opts(ms).bundle is None

	def test_conflicting_bundles_rejected(self):
		with pytest.raises(ValidationError, match="different bundles"):
			_opts(_parse(_m("Skill", "a", bundle="t/p"), _m("Skill", "b", bundle="t/q")))
		with pytest.raises(ValidationError, match="must match"):
			_opts(_parse(_m("Skill", "a", bundle="t/p")), bundle="t/q")

	@pytest.mark.parametrize("name", ["", "/a", "a/", "a//b", "a/b/c/d", "a b", "x/revisions", "revisions"])
	def test_bad_bundle_names(self, name):
		with pytest.raises(ValidationError):
			options.check_bundle_name(name)

	def test_prune_needs_bundle_and_flags_alias(self):
		ms = _parse(_skill("a"))
		with pytest.raises(ValidationError, match="needs a bundle"):
			_opts(ms, prune=True)
		with pytest.raises(ValidationError, match="only applies together"):
			_opts(ms, bundle="b", pruneExternal=True)
		with pytest.raises(ValidationError, match="needs a bundle"):
			_opts(ms, expected_revision=1)
		o = _opts(ms, bundle="b", prune="true", pruneExternal=1, sourceRef="git:abc", expectedRevision="3")
		assert (o.prune, o.prune_external, o.source_ref, o.expected_revision) == (True, True, "git:abc", 3)

	def test_takeover_flag_needs_a_bundle(self):
		ms = _parse(_skill("a"))
		with pytest.raises(ValidationError, match="takeover needs a bundle"):
			_opts(ms, takeover=True)
		assert _opts(ms, bundle="b", takeOver="1").takeover is True
		assert _opts(ms, bundle="b").takeover is False

	def test_manifest_roundtrip_keeps_bundle(self):
		(m,) = _parse(_m("Skill", "a", {"title": "A"}, bundle="t/p"))
		assert schemas.parse_manifest(m.to_raw()) == m


class TestRoutes:
	def test_greedy_bundle_param(self):
		route, params = registry.match("config/bundles/team/prod", "GET")
		assert route.operation_id == "getConfigBundle" and params == {"bundle": "team/prod"}
		route, params = registry.match("config/bundles/solo", "GET")
		assert params == {"bundle": "solo"}

	def test_revision_routes_win_over_bundle_route(self):
		route, params = registry.match("config/bundles/team/prod/revisions", "GET")
		assert route.operation_id == "listConfigRevisions" and params == {"bundle": "team/prod"}
		route, params = registry.match("config/bundles/team/prod/revisions/7", "GET")
		assert route.operation_id == "getConfigRevision" and params == {"bundle": "team/prod", "revision": "7"}

	def test_existing_routes_unchanged(self):
		assert registry.match("config/plan", "POST")[0].operation_id == "planConfig"
		assert registry.match("config/bundles", "GET")[0].operation_id == "listConfigBundles"

	def test_openapi_has_plain_path_params(self):
		spec = openapi.get_openapi_spec()
		op = spec["paths"]["/huf/api/v1/config/bundles/{bundle}/revisions/{revision}"]["get"]
		assert [p["name"] for p in op["parameters"]] == ["bundle", "revision"]
		assert not any(":path" in p for p in spec["paths"])


class TestKindSchemas:
	def test_every_kind_has_a_schema(self):
		kinds = kind_schemas.describe_kinds()
		assert [k["kind"] for k in kinds] == appliers.supported_kinds()
		for k in kinds:
			spec = k["schema"]["properties"]["spec"]
			assert spec["additionalProperties"] is False and spec["properties"]
			assert k["schema"]["properties"]["kind"] == {"const": k["kind"]}

	def test_fields_tables_and_secret_ref(self):
		agent = kind_schemas.kind_schema("Agent")["properties"]["spec"]["properties"]
		assert agent["temperature"] == {"type": "number"}
		assert agent["agent_modality"]["enum"] == ["Text", "Voice", "Both"]
		assert agent["skills"]["items"]["required"] == ["skill"] and agent["skills"]["x-references"] == "Skill"
		mcp = kind_schemas.kind_schema("McpServer")["properties"]["spec"]["properties"]
		assert mcp["auth"]["properties"]["secretRef"]["type"] == "string"
		assert "stash://" in mcp["auth"]["properties"]["secretRef"]["description"]
		assert kind_schemas.kind_schema("Nope") is None


class _ExternalSkill(SkillApplier):
	"""A kind that reaches a third party: runs after local writes and reports an operation id."""

	kind = "ExtSkill"
	external = True
	calls: list = []

	def create(self, manifest):
		super().create(manifest)
		_ExternalSkill.calls.append(("create", manifest.name))
		return {"operation_id": f"op_{manifest.name}"}

	def update(self, doc, manifest):
		super().update(doc, manifest)
		_ExternalSkill.calls.append(("update", manifest.name))
		return {"operation_id": f"op_{manifest.name}"}

	def delete(self, docname):
		_ExternalSkill.calls.append(("delete", docname))
		super().delete(docname)

	def unlink(self, docname):
		_ExternalSkill.calls.append(("unlink", docname))


class _GatedSkill(SkillApplier):
	"""A kind with its own permission rule: names starting `deny-` are refused."""

	kind = "GatedSkill"

	def check_permission(self, action, manifest=None, doc=None):
		name = manifest.name if manifest else (doc.name if doc else "")
		return not name.startswith("deny-") and super().check_permission(action, manifest, doc)


class TestConfigBundlesLive(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		_ExternalSkill.calls = []
		for cls in (_ExternalSkill, _GatedSkill):
			appliers.register(cls())
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		for kind in ("ExtSkill", "GatedSkill"):
			appliers._REGISTRY.pop(kind, None)
			if kind in appliers.APPLY_ORDER:
				appliers.APPLY_ORDER.remove(kind)
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for name in frappe.get_all("Skill", filters={"name": ["like", "cfgb-%"]}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Skill", filters={"name": ["like", "deny-cfgb%"]}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"bundle": ["like", "cfgb%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "%cfgb-%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Revision", filters={"bundle": ["like", "cfgb%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Revision", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _plan(self, manifests, **kw):
		parsed = _parse(*manifests)
		return engine.plan(parsed, options.PlanOptions(**kw))

	def _apply(self, manifests, atomic=False, dry_run=False, **kw):
		parsed = _parse(*manifests)
		return engine.apply(parsed, atomic=atomic, dry_run=dry_run, opts=options.PlanOptions(**kw))

	def _bundle(self, *names, **kw):
		return self._apply([_skill(n) for n in names], bundle=BUNDLE, **kw)

	# --- revisions ------------------------------------------------------------

	def test_first_apply_writes_revision_one_with_manifests(self):
		res = self._bundle("cfgb-a", "cfgb-b", source_ref="git:1")
		assert res["applied"] and res["revision"] == 1 and res["revision_created"] is True
		state = revisions.bundle_state(BUNDLE)
		assert state["revision"] == 1 and sorted(r["name"] for r in state["resources"]) == ["cfgb-a", "cfgb-b"]
		rev = revisions.get_revision(BUNDLE, 1)
		assert rev["source_ref"] == "git:1" and rev["resource_count"] == 2
		assert [m["metadata"]["name"] for m in rev["manifests"]] == ["cfgb-a", "cfgb-b"]
		assert frappe.db.get_value("Huf Config Resource", "Skill-cfgb-a", "bundle") == BUNDLE

	def test_every_bundle_read_endpoint_renders_as_json_after_a_revision(self):
		"""Revision and ledger rows carry datetimes: the list, the bundle, the revisions and one revision must all serialise."""
		from huf.api.v1.config import handlers
		from huf.api.v1.context import AuthMode, RequestContext
		from huf.api.v1.router import ApiV1Router

		self._bundle("cfgb-a", source_ref="git:1")
		context = RequestContext(user="Administrator", auth_mode=AuthMode.SESSION)
		router = ApiV1Router("huf/api/v1/config/bundles", 200)
		bodies = {
			"list": handlers.handle_list_bundles(context),
			"bundle": handlers.handle_get_bundle(context, BUNDLE),
			"revisions": handlers.handle_list_revisions(context, BUNDLE),
			"revision": handlers.handle_get_revision(context, BUNDLE, "1"),
		}
		for label, data in bodies.items():
			response = router._render_success(data, "req-1")
			assert response.status_code == 200, label
			assert json.loads(response.get_data(as_text=True))["data"], label
		assert any(b["bundle"] == BUNDLE and b["revision"] == 1 for b in bodies["list"]["bundles"])

	def test_noop_reapply_adds_no_revision_but_new_source_does(self):
		self._bundle("cfgb-a", source_ref="git:1")
		again = self._bundle("cfgb-a", source_ref="git:1")
		assert again["summary"]["noop"] == 1 and again["revision"] == 1 and again["revision_created"] is False
		moved = self._bundle("cfgb-a", source_ref="git:2")
		assert moved["revision"] == 2 and moved["revision_created"] is True
		assert [r["revision"] for r in revisions.list_revisions(BUNDLE)] == [2, 1]

	def test_one_field_change_is_one_update_and_rollback_restores(self):
		self._apply([_skill("cfgb-a", description="v1")], bundle=BUNDLE)
		changed = self._apply([_skill("cfgb-a", description="v2")], bundle=BUNDLE)
		assert changed["summary"]["update"] == 1 and changed["revision"] == 2
		first = revisions.get_revision(BUNDLE, 1)["manifests"]
		back = engine.apply(_parse(*first), opts=options.PlanOptions(bundle=BUNDLE))
		assert back["revision"] == 3 and back["summary"]["update"] == 1
		assert frappe.db.get_value("Skill", "cfgb-a", "description") == "v1"

	def test_unchanged_existing_resource_is_adopted_into_the_bundle(self):
		self._apply([_skill("cfgb-a")])  # applied with no bundle
		assert not frappe.db.get_value("Huf Config Resource", "Skill-cfgb-a", "bundle")
		res = self._bundle("cfgb-a")
		assert res["summary"]["noop"] == 1 and res["revision"] == 1
		assert frappe.db.get_value("Huf Config Resource", "Skill-cfgb-a", "bundle") == BUNDLE
		self._bundle("cfgb-b")
		pruned = self._apply([_skill("cfgb-b")], bundle=BUNDLE, prune=True)
		assert not frappe.db.exists("Skill", "cfgb-a") and pruned["summary"]["delete"] == 1

	def test_resource_of_another_bundle_is_refused_without_takeover(self):
		self._apply([_skill("cfgb-a", description="v1")], bundle=BUNDLE)
		other = "cfgb/other"
		for spec in ({"description": "v1"}, {"description": "v2"}):  # noop (adopt) and update are both refused
			res = self._apply([_skill("cfgb-a", **spec)], bundle=other)
			(item,) = res["items"]
			assert item["action"] == "error" and item["error"]["code"] == "owned_by_other_bundle", item
			assert BUNDLE in item["error"]["message"]
		assert frappe.db.get_value("Huf Config Resource", "Skill-cfgb-a", "bundle") == BUNDLE
		assert frappe.db.get_value("Skill", "cfgb-a", "description") == "v1"
		assert self._apply([_skill("cfgb-b")], bundle=other, prune=True)["summary"].get("delete", 0) == 0
		assert frappe.db.exists("Skill", "cfgb-a")

	def test_takeover_moves_the_resource(self):
		self._apply([_skill("cfgb-a")], bundle=BUNDLE)
		other = "cfgb/other"
		plan = engine.plan(_parse(_skill("cfgb-a")), options.PlanOptions(bundle=other, takeover=True), save=False)
		assert plan["items"][0]["takeover_from"] == BUNDLE and plan["items"][0]["action"] == "noop"
		res = self._apply([_skill("cfgb-a", description="mine")], bundle=other, takeover=True)
		assert res["items"][0]["status"] == "applied" and res["items"][0]["takeover_from"] == BUNDLE
		assert frappe.db.get_value("Huf Config Resource", "Skill-cfgb-a", "bundle") == other
		assert self._apply([_skill("cfgb-b")], bundle=BUNDLE, prune=True)["summary"].get("delete", 0) == 0

	def test_unbundled_apply_keeps_the_owner(self):
		self._apply([_skill("cfgb-a", description="v1")], bundle=BUNDLE)
		self._apply([_skill("cfgb-a", description="v2")])
		assert frappe.db.get_value("Huf Config Resource", "Skill-cfgb-a", "bundle") == BUNDLE

	def test_unbundled_apply_writes_no_revision(self):
		res = self._apply([_skill("cfgb-a")])
		assert res["applied"] and "revision_created" in res and res["revision_created"] is False
		assert frappe.db.count("Huf Config Revision", {"bundle": ["like", "cfgb%"]}) == 0

	def test_stale_expectation_writes_no_revision(self):
		self._bundle("cfgb-a")
		with pytest.raises(PlanStaleError):
			engine.apply(_parse(_skill("cfgb-a")), opts=options.PlanOptions(bundle=BUNDLE), expect_plan_id="pl_nope")
		assert revisions.current_number(BUNDLE) == 1

	def test_expected_revision_conflict(self):
		self._bundle("cfgb-a")
		with pytest.raises(RevisionConflictError):
			self._apply([_skill("cfgb-a")], bundle=BUNDLE, expected_revision=0)
		assert self._apply([_skill("cfgb-a", description="x")], bundle=BUNDLE, expected_revision=1)["revision"] == 2

	# --- saved plans ----------------------------------------------------------

	def test_plan_returns_id_and_apply_plan_id_applies_it(self):
		manifests = [_skill("cfgb-a")]
		plan = self._plan(manifests, bundle=BUNDLE)
		assert plan["plan_id"].startswith("pl_") and plan["revision"] == 0
		assert plan["plan_id"] == self._plan(manifests, bundle=BUNDLE)["plan_id"]
		assert not frappe.db.exists("Skill", "cfgb-a")
		frappe.local.form_dict = frappe._dict(plan_id=plan["plan_id"], atomic=True)
		res = config_apply.handle_apply(self._ctx())
		assert res["applied"] and res["plan_id"] == plan["plan_id"] and res["revision"] == 1
		assert frappe.db.exists("Skill", "cfgb-a")

	def test_stale_plan_is_refused_and_writes_nothing(self):
		plan = self._plan([_skill("cfgb-a")], bundle=BUNDLE)
		frappe.get_doc({"doctype": "Skill", "skill_name": "cfgb-a", "title": "Raced", "source_type": "Local"}).insert()
		frappe.local.form_dict = frappe._dict(plan_id=plan["plan_id"])
		with pytest.raises(PlanStaleError):
			config_apply.handle_apply(self._ctx())
		assert frappe.db.get_value("Skill", "cfgb-a", "title") == "Raced"
		assert revisions.current_number(BUNDLE) == 0

	def test_plan_goes_stale_when_the_bundle_revision_moves(self):
		plan = self._plan([_skill("cfgb-a")], bundle=BUNDLE)
		self._bundle("cfgb-z")
		frappe.local.form_dict = frappe._dict(plan_id=plan["plan_id"])
		with pytest.raises(PlanStaleError):
			config_apply.handle_apply(self._ctx())

	def test_unknown_plan_other_user_and_mixed_body(self):
		plan = self._plan([_skill("cfgb-a")])
		for bad in ("pl_unknown", "nope", None):
			frappe.local.form_dict = frappe._dict(plan_id=bad) if bad else frappe._dict(plan_id="")
			with pytest.raises((PlanNotFoundError, ValidationError)):
				config_apply.handle_apply(self._ctx())
		frappe.local.form_dict = frappe._dict(plan_id=plan["plan_id"], manifests=[_skill("cfgb-a")])
		with pytest.raises(ValidationError, match="replaces the request body"):
			config_apply.handle_apply(self._ctx())
		frappe.set_user("Guest")
		with pytest.raises(PlanNotFoundError):
			from huf.api.v1.config import saved_plans

			saved_plans.load(plan["plan_id"])

	def test_plan_endpoint_parses_bundle_options(self):
		frappe.local.form_dict = frappe._dict(manifests=[_skill("cfgb-a")], bundle=BUNDLE, prune=True)
		plan = config_apply.handle_plan(self._ctx())
		assert plan["bundle"] == BUNDLE and plan["summary"]["delete"] == 0

	# --- prune ----------------------------------------------------------------

	def test_prune_deletes_only_what_the_bundle_dropped(self):
		self._bundle("cfgb-a", "cfgb-b")
		self._apply([_skill("cfgb-other")], bundle="cfgb/other")
		self._apply([_skill("cfgb-free")])
		plan = self._plan([_skill("cfgb-a")], bundle=BUNDLE, prune=True)
		deletes = [i for i in plan["items"] if i["action"] == "delete"]
		assert [d["name"] for d in deletes] == ["cfgb-b"] and plan["summary"]["delete"] == 1
		assert frappe.db.exists("Skill", "cfgb-b")  # plan writes nothing
		res = self._apply([_skill("cfgb-a")], bundle=BUNDLE, prune=True)
		assert res["applied"] and not frappe.db.exists("Skill", "cfgb-b")
		assert not frappe.db.exists("Huf Config Resource", "Skill-cfgb-b")
		assert frappe.db.exists("Skill", "cfgb-other") and frappe.db.exists("Skill", "cfgb-free")
		assert res["revision"] == 2 and res["summary"]["delete"] == 1

	def test_without_prune_nothing_is_deleted(self):
		self._bundle("cfgb-a", "cfgb-b")
		res = self._apply([_skill("cfgb-a")], bundle=BUNDLE)
		assert "delete" not in res["summary"] and frappe.db.exists("Skill", "cfgb-b")

	def test_prune_is_skipped_when_a_write_failed(self):
		self._bundle("cfgb-a", "cfgb-b")
		res = self._apply([_skill("cfgb-a"), _m("Agent", "cfgb-bad", {"provider": "No Such Provider"})], bundle=BUNDLE, prune=True)
		assert res["applied"] is False
		by = {i["name"]: i for i in res["items"]}
		assert by["cfgb-bad"]["status"] == "failed" and by["cfgb-b"]["status"] == "skipped"
		assert frappe.db.exists("Skill", "cfgb-b") and revisions.current_number(BUNDLE) == 1

	def test_prune_of_a_missing_doc_only_clears_the_ledger(self):
		self._bundle("cfgb-a", "cfgb-b")
		frappe.delete_doc("Skill", "cfgb-b", force=True, ignore_permissions=True)
		res = self._apply([_skill("cfgb-a")], bundle=BUNDLE, prune=True)
		assert res["applied"] and not frappe.db.exists("Huf Config Resource", "Skill-cfgb-b")

	def test_prune_external_unlinks_unless_pruneExternal(self):
		manifests = [_m("ExtSkill", "cfgb-x", {"title": "X"}), _skill("cfgb-a")]
		self._apply(manifests, bundle=BUNDLE)
		plan = self._plan([_skill("cfgb-a")], bundle=BUNDLE, prune=True)
		assert plan["summary"].get("unlink") == 1 and plan["summary"]["delete"] == 0
		self._apply([_skill("cfgb-a")], bundle=BUNDLE, prune=True)
		assert frappe.db.exists("Skill", "cfgb-x") and not frappe.db.exists("Huf Config Resource", "ExtSkill-cfgb-x")
		assert ("unlink", "cfgb-x") in _ExternalSkill.calls
		self._apply(manifests, bundle=BUNDLE)
		res = self._apply([_skill("cfgb-a")], bundle=BUNDLE, prune=True, prune_external=True)
		assert res["summary"]["delete"] == 1 and not frappe.db.exists("Skill", "cfgb-x")

	# --- ordering, atomicity, external effects ---------------------------------

	def test_external_items_run_last_and_report_submitted(self):
		manifests = [_m("ExtSkill", "cfgb-x", {"title": "X"}), _skill("cfgb-a")]
		plan = self._plan(manifests, bundle=BUNDLE)
		assert [i["kind"] for i in plan["items"]] == ["Skill", "ExtSkill"] and plan["items"][1]["external"] is True
		assert _ExternalSkill.calls == []  # plan makes no external call
		res = self._apply(manifests, bundle=BUNDLE)
		ext = res["items"][1]
		assert ext["status"] == "submitted" and ext["operation_id"] == "op_cfgb-x" and res["applied"]

	def test_local_failure_skips_external_and_atomic_rolls_back(self):
		manifests = [_skill("cfgb-a"), _m("Agent", "cfgb-bad", {"provider": "No Such Provider"}), _m("ExtSkill", "cfgb-x", {"title": "X"})]
		res = self._apply(manifests, atomic=True, bundle=BUNDLE)
		by = {i["name"]: i["status"] for i in res["items"]}
		assert res["applied"] is False
		assert by == {"cfgb-a": "rolled_back", "cfgb-bad": "failed", "cfgb-x": "skipped"}
		assert not frappe.db.exists("Skill", "cfgb-a") and _ExternalSkill.calls == []
		assert not frappe.db.exists("Huf Config Resource", "Skill-cfgb-a")
		assert revisions.current_number(BUNDLE) == 0

	def test_non_atomic_failure_keeps_local_writes_but_skips_external(self):
		manifests = [_skill("cfgb-a"), _m("Agent", "cfgb-bad", {"provider": "No Such Provider"}), _m("ExtSkill", "cfgb-x", {"title": "X"})]
		res = self._apply(manifests, bundle=BUNDLE)
		by = {i["name"]: i["status"] for i in res["items"]}
		assert by == {"cfgb-a": "applied", "cfgb-bad": "failed", "cfgb-x": "skipped"}
		assert frappe.db.exists("Skill", "cfgb-a") and _ExternalSkill.calls == []

	def test_atomic_failure_restores_pruned_resources(self):
		self._bundle("cfgb-a", "cfgb-b")
		res = self._apply([_skill("cfgb-a", description="new"), _m("Agent", "cfgb-bad", {"provider": "No Such Provider"})], atomic=True, bundle=BUNDLE, prune=True)
		assert res["applied"] is False
		assert frappe.db.exists("Skill", "cfgb-b") and frappe.db.exists("Huf Config Resource", "Skill-cfgb-b")
		assert not frappe.db.get_value("Skill", "cfgb-a", "description")
		assert revisions.current_number(BUNDLE) == 1

	# --- permission hook --------------------------------------------------------

	def test_applier_check_permission_is_the_gate(self):
		res = self._apply([_m("GatedSkill", "deny-cfgb-1", {"title": "N"}), _m("GatedSkill", "cfgb-ok", {"title": "Y"})])
		by = {i["name"]: i for i in res["items"]}
		assert by["deny-cfgb-1"]["action"] == "error" and by["deny-cfgb-1"]["error"]["code"] == "authorization_failed"
		assert by["cfgb-ok"]["status"] == "applied" and not frappe.db.exists("Skill", "deny-cfgb-1")

	def test_default_check_permission_is_frappe_permission(self):
		applier = appliers.get_applier("Skill")
		assert applier.check_permission("create") is True
		frappe.set_user("Guest")
		assert applier.check_permission("create") is False

	def test_ledger_and_revisions_are_written_by_a_role_without_access_to_them(self):
		email = "cfgb-svc@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Svc", "send_welcome_email": 0,
				"roles": [{"role": "System Manager"}]}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"),
				frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.set_user(email)
		res = self._bundle("cfgb-a")
		assert res["applied"] and res["revision"] == 1

	# --- discovery endpoints ----------------------------------------------------

	def _ctx(self, scopes=None):
		return RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION, credential_scopes=scopes)

	def test_bundle_endpoints(self):
		self._bundle("cfgb-a", source_ref="git:1")
		self._bundle("cfgb-a", source_ref="git:2")
		ctx = self._ctx()
		frappe.local.form_dict = frappe._dict()
		listed = config_bundles.handle_list_bundles(ctx)["bundles"]
		assert any(b["bundle"] == BUNDLE and b["revision"] == 2 for b in listed)
		got = config_bundles.handle_get_bundle(ctx, BUNDLE)
		assert got["revision"] == 2 and got["current"]["source_ref"] == "git:2" and got["resources"][0]["name"] == "cfgb-a"
		history = config_bundles.handle_list_revisions(ctx, BUNDLE)["revisions"]
		assert [r["revision"] for r in history] == [2, 1]
		frappe.local.form_dict = frappe._dict(limit=1, offset=1)
		assert [r["revision"] for r in config_bundles.handle_list_revisions(ctx, BUNDLE)["revisions"]] == [1]
		one = config_bundles.handle_get_revision(ctx, BUNDLE, "1")
		assert one["manifests"][0]["spec"]["title"] == "cfgb-a" and "manifests" not in history[0]
		with pytest.raises(NotFoundError):
			config_bundles.handle_get_revision(ctx, BUNDLE, "9")
		with pytest.raises(NotFoundError):
			config_bundles.handle_get_bundle(ctx, "cfgb/none")
		with pytest.raises(ValidationError):
			config_bundles.handle_get_revision(ctx, BUNDLE, "x")

	def test_bundle_endpoints_need_scope_and_read_access(self):
		self._bundle("cfgb-a")
		with pytest.raises(AuthorizationError):
			config_bundles.handle_get_bundle(self._ctx(["agents:read"]), BUNDLE)
		frappe.set_user("Guest")
		with pytest.raises(AuthorizationError):
			config_bundles.handle_get_bundle(self._ctx(), BUNDLE)

	def test_kinds_endpoint(self):
		data = config_bundles.handle_kinds(self._ctx())
		assert "Agent" in [k["kind"] for k in data["kinds"]]
		json.dumps(data)

	def test_openapi_snapshot_documents_new_routes(self):
		paths = openapi.get_openapi_spec()["paths"]
		for p in ("/config/kinds", "/config/bundles", "/config/bundles/{bundle}",
			"/config/bundles/{bundle}/revisions", "/config/bundles/{bundle}/revisions/{revision}"):
			assert f"/huf/api/v1{p}" in paths
