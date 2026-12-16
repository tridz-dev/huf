"""Allowlisted Studio patch ops, compact tree read and the propose/confirm boundary."""

# ruff: noqa: S101, SLF001

import copy
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
import pytest

from huf.ai.deskai.restore import studio_patch_api as api
from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.restore import studio_draft, studio_patch
from huf.ai.deskai.tests.test_studio_action_api import ACTOR, REVISION, SITE
from huf.ai.deskai.tests.test_studio_draft import target
from huf.ai.deskai.tools import read_tools


def tree():
	return [
		{
			"componentId": "root",
			"componentName": "div",
			"originalElement": "body",
			"baseStyles": {"color": "var(--ink-gray-8)"},
			"children": [
				{
					"componentId": "container-a1b2",
					"componentName": "container",
					"originalElement": "div",
					"children": [
						{
							"componentId": "TextBlock-c3d4",
							"componentName": "TextBlock",
							"componentProps": {"text": "Current overview", "tag": "h2", "size": 3, "nested": {"a": 1}},
						},
						{"componentId": "Btn-1", "componentName": "Button", "componentProps": {"label": "Go"}},
					],
				}
			],
		}
	]


def resources():
	return [
		{
			"resource_name": "loans",
			"resource_type": "Document List",
			"document_type": "Loan",
			"filters": json.dumps({"status": ["!=", "Closed"]}),
		},
		{"resource_name": "api1", "resource_type": "API Resource", "document_type": None, "filters": None},
	]


def run(ops, blocks=None, rows=None, field_ok=None):
	return studio_patch.apply_patch(blocks if blocks is not None else tree(), rows if rows is not None else resources(), ops, field_ok=field_ok)


def find(blocks, cid):
	return studio_patch.find_block(blocks, cid)[0]


# ---------------------------------------------------------------- set_prop
def test_set_prop_changes_one_prop_and_leaves_rest_byte_identical():
	original = tree()
	out, _, diff = run([{"op": "set_prop", "target": "Btn-1", "prop": "label", "value": "Open"}], original)
	assert find(out, "Btn-1")["componentProps"]["label"] == "Open"
	assert find(original, "Btn-1")["componentProps"]["label"] == "Go"  # input untouched
	expected = tree()
	expected[0]["children"][0]["children"][1]["componentProps"]["label"] = "Open"
	assert json.dumps(out) == json.dumps(expected)
	assert diff == [{"op": "set_prop", "target": "Btn-1", "path": "componentProps.label", "before": "Go", "after": "Open"}]


@pytest.mark.parametrize(
	"prop,value",
	[
		("script", "x"),
		("innerHTML", "x"),
		("onClick", "x"),
		("style", "x"),
		("bad-name", "x"),
		("label", "<b>hi</b>"),
		("label", "javascript:alert(1)"),
		("label", "{{ a + b }}"),
		("label", "{{ frappe.call() }}"),
		("label", "x" * 501),
		("label", {"a": 1}),
		("nested", "x"),
	],
)
def test_set_prop_rejects_unsafe(prop, value):
	with pytest.raises(ContractError):
		run([{"op": "set_prop", "target": "TextBlock-c3d4", "prop": prop, "value": value}])


def test_set_prop_allows_thin_accessor():
	out, _, _ = run([{"op": "set_prop", "target": "Btn-1", "prop": "label", "value": "{{ loans.data[0] }}"}])
	assert find(out, "Btn-1")["componentProps"]["label"] == "{{ loans.data[0] }}"


# ---------------------------------------------------------------- set_style
def test_set_style_accepts_tokens_and_lengths_and_can_clear():
	ops = [{"op": "set_style", "target": "Btn-1", "style": {"color": "var(--ink-gray-8)", "padding": "8px 12px", "display": "flex"}}]
	out, _, diff = run(ops)
	assert find(out, "Btn-1")["baseStyles"] == {"color": "var(--ink-gray-8)", "padding": "8px 12px", "display": "flex"}
	assert len(diff) == 3
	cleared, _, _ = run([{"op": "set_style", "target": "root", "style": {"color": None}}], out)
	assert "color" not in find(cleared, "root")["baseStyles"]


def test_set_style_mobile_breakpoint():
	out, _, _ = run([{"op": "set_style", "target": "Btn-1", "breakpoint": "mobile", "style": {"gap": "4px"}}])
	assert find(out, "Btn-1")["mobileStyles"] == {"gap": "4px"}


@pytest.mark.parametrize(
	"style",
	[
		{"color": "#ff0000"},
		{"color": "red"},
		{"color": "rgb(1,2,3)"},
		{"backgroundColor": "hsl(0 0% 0%)"},
		{"backgroundColor": "var(--a) var(--b)"},
		{"border": "1px solid red"},
		{"border": "1px solid #fff"},
		{"padding": "calc(1px + 2px)"},
		{"padding": "url(http://x)"},
		{"padding": "1px; color: red"},
		{"width": "expression(alert(1))"},
		{"background": "var(--surface-base)"},
		{"behavior": "x"},
		{"color": "var(--x, red)"},
		{"padding": "1 2 3 4 5"},
	],
)
def test_set_style_rejects_raw_colors_and_unknown(style):
	with pytest.raises(ContractError):
		run([{"op": "set_style", "target": "Btn-1", "style": style}])


def test_set_style_rejects_bad_breakpoint_and_empty():
	with pytest.raises(ContractError):
		run([{"op": "set_style", "target": "Btn-1", "breakpoint": "huge", "style": {"gap": "1px"}}])
	with pytest.raises(ContractError):
		run([{"op": "set_style", "target": "Btn-1", "style": {}}])


# ---------------------------------------------------------------- set_text
def test_set_text_changes_literal_textblock():
	out, _, diff = run([{"op": "set_text", "target": "TextBlock-c3d4", "text": "Daily overview"}])
	assert find(out, "TextBlock-c3d4")["componentProps"]["text"] == "Daily overview"
	assert diff[0]["before"] == "Current overview"


@pytest.mark.parametrize("text", ["<h1>x</h1>", "{{ x }}", "javascript:1", "", "   ", "a" * 2001, 5])
def test_set_text_rejects_active_or_bad_content(text):
	with pytest.raises(ContractError):
		run([{"op": "set_text", "target": "TextBlock-c3d4", "text": text}])


def test_set_text_rejects_non_textblock_and_dynamic_existing():
	with pytest.raises(ContractError):
		run([{"op": "set_text", "target": "Btn-1", "text": "x"}])
	blocks = tree()
	blocks[0]["children"][0]["children"][0]["componentProps"]["text"] = "{{ user }}"
	with pytest.raises(ContractError):
		run([{"op": "set_text", "target": "TextBlock-c3d4", "text": "x"}], blocks)


# ---------------------------------------------------------------- set_filter
def test_set_filter_sets_changes_and_removes():
	out, rows, diff = run([{"op": "set_filter", "resource": "loans", "field": "status", "operator": "=", "value": "Open"}])
	assert json.loads(rows[0]["filters"]) == {"status": "Open"}
	assert diff[0]["before"] == ["!=", "Closed"] and diff[0]["after"] == "Open"
	_, rows, _ = run([{"op": "set_filter", "resource": "loans", "field": "due", "operator": "in", "value": ["a", "b"]}])
	assert json.loads(rows[0]["filters"])["due"] == ["in", ["a", "b"]]
	_, rows, _ = run([{"op": "set_filter", "resource": "loans", "field": "status", "operator": "remove", "value": None}])
	assert json.loads(rows[0]["filters"]) == {}


def test_set_filter_does_not_mutate_input_rows():
	rows = resources()
	run([{"op": "set_filter", "resource": "loans", "field": "status", "operator": "=", "value": "Open"}], None, rows)
	assert json.loads(rows[0]["filters"]) == {"status": ["!=", "Closed"]}


@pytest.mark.parametrize(
	"op",
	[
		{"resource": "nope", "field": "status", "operator": "=", "value": "x"},
		{"resource": "api1", "field": "status", "operator": "=", "value": "x"},
		{"resource": "loans", "field": "status", "operator": "; drop", "value": "x"},
		{"resource": "loans", "field": "bad field", "operator": "=", "value": "x"},
		{"resource": "loans", "field": "status", "operator": "=", "value": "<script>"},
		{"resource": "loans", "field": "status", "operator": "=", "value": "{{ a + b }}"},
		{"resource": "loans", "field": "status", "operator": "in", "value": "x"},
		{"resource": "loans", "field": "status", "operator": "=", "value": {"a": 1}},
	],
)
def test_set_filter_rejects_bad_input(op):
	with pytest.raises(ContractError):
		run([{"op": "set_filter", **op}])


def test_set_filter_rejects_unreadable_field():
	op = {"op": "set_filter", "resource": "loans", "field": "secret", "operator": "=", "value": "x"}
	with pytest.raises(ContractError):
		run([op], field_ok=lambda doctype, field: field != "secret")
	run([op], field_ok=lambda doctype, field: True)


# ---------------------------------------------------------------- remove
def test_remove_deletes_block_and_subtree_only():
	out, _, diff = run([{"op": "remove", "target": "container-a1b2"}])
	assert out[0]["children"] == []
	assert diff[0]["before"] == "container (3 block(s))"
	out, _, _ = run([{"op": "remove", "target": "Btn-1"}])
	assert [c["componentId"] for c in out[0]["children"][0]["children"]] == ["TextBlock-c3d4"]


def test_remove_rejects_root_and_unknown_and_duplicate():
	with pytest.raises(ContractError):
		run([{"op": "remove", "target": "root"}])
	with pytest.raises(ContractError):
		run([{"op": "remove", "target": "missing"}])
	blocks = tree()
	blocks[0]["children"].append(copy.deepcopy(blocks[0]["children"][0]["children"][1]))
	with pytest.raises(ContractError):
		run([{"op": "remove", "target": "Btn-1"}], blocks)
	with pytest.raises(ContractError):
		run([{"op": "remove", "target": "../root"}])


# ---------------------------------------------------------------- insert
def test_insert_static_heading_from_registry():
	out, _, diff = run([{"op": "insert", "parent": "container-a1b2", "kind": "heading", "spec": {"text": "Recent activity"}, "index": 0}])
	children = find(out, "container-a1b2")["children"]
	assert len(children) == 3
	assert children[0]["componentName"] == "TextBlock"
	assert children[0]["componentProps"]["text"] == "Recent activity"
	assert diff[0]["op"] == "insert"
	ids = [b["componentId"] for b in studio_patch.walk(out)]
	assert len(ids) == len(set(ids))


def test_insert_twice_gets_unique_ids():
	op = {"op": "insert", "parent": "container-a1b2", "kind": "heading", "spec": {"text": "A"}}
	out, _, _ = run([op, {**op, "spec": {"text": "B"}}])
	ids = [b["componentId"] for b in studio_patch.walk(out)]
	assert len(ids) == len(set(ids)) == 6


@pytest.mark.parametrize(
	"op",
	[
		{"parent": "container-a1b2", "kind": "data_table", "spec": {}},
		{"parent": "container-a1b2", "kind": "board", "spec": {"binding": "x"}},
		{"parent": "container-a1b2", "kind": "empty_state", "spec": {"title": "x"}},
		{"parent": "container-a1b2", "kind": "script", "spec": {}},
		{"parent": "container-a1b2", "kind": "heading", "spec": {"text": "<script>"}},
		{"parent": "container-a1b2", "kind": "heading", "spec": {"text": "x", "extra": 1}},
		{"parent": "container-a1b2", "kind": "heading", "spec": "x"},
		{"parent": "TextBlock-c3d4", "kind": "heading", "spec": {"text": "x"}},
		{"parent": "container-a1b2", "kind": "heading", "spec": {"text": "x"}, "index": 9},
		{"parent": "container-a1b2", "kind": "heading", "spec": {"text": "x"}, "index": -1},
		{"parent": "nope", "kind": "heading", "spec": {"text": "x"}},
	],
)
def test_insert_rejects_bad_input(op):
	with pytest.raises(ContractError):
		run([{"op": "insert", **op}])


# ---------------------------------------------------------------- whole patch
def test_patch_is_all_or_nothing_and_names_failing_op():
	ops = [
		{"op": "set_prop", "target": "Btn-1", "prop": "label", "value": "ok"},
		{"op": "set_style", "target": "Btn-1", "style": {"color": "#000"}},
	]
	with pytest.raises(ContractError, match=r"ops\[1\] set_style"):
		run(ops)


@pytest.mark.parametrize(
	"ops",
	[
		[],
		"nope",
		[{"op": "eval", "target": "x"}],
		[{"op": "set_prop", "target": "Btn-1", "prop": "label"}],
		[{"op": "set_prop", "target": "Btn-1", "prop": "label", "value": "x", "extra": 1}],
		[{"op": "set_script", "target": "root", "value": "alert(1)"}],
		[{"op": "set_prop", "target": "Btn-1", "prop": "label", "value": "x"}] * 21,
	],
)
def test_shape_errors(ops):
	with pytest.raises(ContractError):
		run(ops)


def test_invalid_input_tree_rejected():
	with pytest.raises(ContractError):
		run([{"op": "remove", "target": "Btn-1"}], [{"componentId": "root", "children": "x"}])


def test_result_must_keep_single_root_and_unique_ids():
	blocks = tree()
	blocks[0]["originalElement"] = "div"
	with pytest.raises(ContractError):
		run([{"op": "set_prop", "target": "Btn-1", "prop": "label", "value": "x"}], blocks)


# ---------------------------------------------------------------- compact tree (S5)
def big_tree(n_sections=40, n_leaves=12):
	sections = [
		{
			"componentId": f"s{i}",
			"componentName": "container",
			"originalElement": "div",
			"children": [
				{"componentId": f"s{i}-t{j}", "componentName": "TextBlock", "componentProps": {"text": f"Some fairly long text {i} {j} " * 3}}
				for j in range(n_leaves)
			],
		}
		for i in range(n_sections)
	]
	return [{"componentId": "root", "componentName": "div", "originalElement": "body", "children": sections}]


def test_compact_tree_small_page_is_complete():
	result = studio_patch.compact_tree(tree())
	assert result["blocks"] == 4
	assert result["truncated"] is False
	assert result["tree"][0]["c"][0]["c"][0]["p"]["text"] == "Current overview"


def test_compact_tree_enforces_budget_with_marker():
	blocks = big_tree()
	result = studio_patch.compact_tree(blocks)
	assert len(json.dumps(result["tree"], separators=(",", ":"))) <= studio_patch.TREE_BUDGET
	assert result["truncated"] is True
	assert result["blocks"] == 1 + 40 + 40 * 12
	assert "more" in json.dumps(result["tree"])


def test_compact_tree_budget_holds_for_pathological_pages():
	wide = [{"componentId": "root", "componentName": "div", "originalElement": "body", "children": [{"componentId": f"c{i}", "componentName": "div"} for i in range(5000)]}]
	deep = node = {"componentId": "d0", "componentName": "div"}
	for i in range(1, 100):
		node["children"] = [{"componentId": f"d{i}", "componentName": "div" * 5}]
		node = node["children"][0]
	for blocks in (wide, [deep]):
		result = studio_patch.compact_tree(blocks, budget=1000)
		assert len(json.dumps(result["tree"], separators=(",", ":"))) <= 1000
		assert result["truncated"] is True


def test_compact_tree_depth_param():
	result = studio_patch.compact_tree(tree(), depth=2)
	assert result["tree"][0]["c"][0]["more"] == 2
	assert result["truncated"] is True


def test_provenance_flags():
	huf = [{"componentId": "root", "originalElement": "body", "children": [{"componentId": "x", "componentName": "huf_generic_actions"}]}]
	assert studio_patch.classify_provenance(huf)["provenance"] == "huf_authored"
	assert studio_patch.classify_provenance(tree())["provenance"] == "customized"
	assert studio_patch.classify_provenance(tree(), app_has_action_spec=True)["provenance"] == "huf_authored"
	themed = studio_patch.classify_provenance(tree(), script="theme()", theme_script="theme()\n")
	assert themed["provenance"] == "huf_authored" and themed["script_customized"] is False
	custom = studio_patch.classify_provenance(tree(), script="alert(1)", theme_script="theme()")
	assert custom["provenance"] == "customized" and custom["script_customized"] is True


# ---------------------------------------------------------------- read tool
@pytest.fixture
def reader(monkeypatch):
	page, app = target()
	page.draft_blocks = json.dumps(tree())
	page.script = "console.log(1)"
	page.page_title = "Dashboard"
	page.get = lambda key, default=None: {"variables": [{"variable_name": "q"}], "resources": resources()}.get(key, default)
	monkeypatch.setattr(read_tools, "_require_capability", lambda cap: None)
	monkeypatch.setattr(frappe, "get_doc", lambda doctype, name=None, **kw: page if doctype == "Studio Page" else app)
	monkeypatch.setattr(frappe, "db", SimpleNamespace(exists=lambda *a, **k: False, get_value=lambda *a, **k: 0), raising=False)
	return page


CTX = {"doctype": "Studio Page", "docname": "dashboard"}


def test_read_tool_returns_compact_flagged_read_only_result(reader):
	result = read_tools._read_studio_page(CTX)
	assert result["applied"] is False
	assert result["provenance"] == "customized"
	assert result["script_length"] == 14 and result["patchable"] is True
	assert result["variables"] == ["q"] and result["resources"][0]["name"] == "loans"
	assert result["modified"] == "2026-12-01 12:00:00"
	reader.check_permission.assert_called_with("read")
	reader.save_draft.assert_not_called()
	reader.save.assert_not_called()
	assert "script" not in json.dumps(result["tree"])


def test_read_tool_subtree_and_errors(reader):
	one = read_tools._read_studio_page(CTX, component_id="container-a1b2")
	assert one["tree"][0]["id"] == "container-a1b2"
	full = read_tools._read_studio_page(CTX, component_id="Btn-1", full=True)
	assert full["subtree"]["componentProps"] == {"label": "Go"}
	for kwargs in ({"component_id": "missing"}, {"depth": 0}, {"depth": "2"}):
		with pytest.raises((ContractError, read_tools.ToolError)):
			read_tools._read_studio_page(CTX, **kwargs)
	with pytest.raises(read_tools.ToolError):
		read_tools._read_studio_page({"doctype": "ToDo", "docname": "x"})


def test_read_tool_denied_without_permission(reader):
	reader.check_permission.side_effect = frappe.PermissionError
	with pytest.raises(frappe.PermissionError):
		read_tools._read_studio_page(CTX)


# ---------------------------------------------------------------- draft adapter + API boundary
def payload(ops, **overrides):
	data = {"version": 1, "app_name": "internal_tools", "page_name": "dashboard", "ops": ops, "known_modified": REVISION}
	data.update(overrides)
	return data


@pytest.fixture
def draft(monkeypatch):
	page, app = target()
	page.draft_blocks = json.dumps(tree())
	page.get = lambda key, default=None: {"resources": resources()}.get(key, default)
	patches = (
		patch.object(studio_draft, "_load_target", return_value=(page, app)),
		patch.object(studio_draft, "studio_draft_supported", return_value=True),
		patch.object(studio_draft, "_field_readable", return_value=True),
	)
	for p in patches:
		p.start()
	yield page, app
	for p in patches:
		p.stop()


OPS = [{"op": "set_text", "target": "TextBlock-c3d4", "text": "Daily overview"}]


def test_adapter_saves_draft_only_under_optimistic_lock(draft):
	page, _ = draft
	result = studio_draft.apply_patch_to_draft(payload(OPS))
	serialized, = page.save_draft.call_args.args
	assert find(json.loads(serialized), "TextBlock-c3d4")["componentProps"]["text"] == "Daily overview"
	assert page.save_draft.call_args.kwargs == {"known_modified": REVISION}
	assert result["draft_only"] is True and result["changes"] == 1 and result["known_modified"] == "2026-12-01 12:05:00"


def test_adapter_preview_writes_nothing(draft):
	page, _ = draft
	assert studio_draft.preview_patch(payload(OPS))[0]["after"] == "Daily overview"
	page.save_draft.assert_not_called()


def test_adapter_applies_filter_change_to_resource_row(draft):
	page, _ = draft
	class Row(SimpleNamespace):
		def get(self, key, default=None):
			return getattr(self, key, default)

	row = Row(resource_name="loans", filters=json.dumps({"status": ["!=", "Closed"]}), resource_type="Document List", document_type="Loan")
	page.get = lambda key, default=None: {"resources": [row]}.get(key, default)
	op = [{"op": "set_filter", "resource": "loans", "field": "status", "operator": "=", "value": "Open"}]
	studio_draft.apply_patch_to_draft(payload(op))
	assert json.loads(row.filters) == {"status": "Open"}


def test_adapter_rejects_stale_modified(draft):
	page, _ = draft
	page.reject_if_stale.side_effect = frappe.ValidationError("stale")
	with pytest.raises(frappe.ValidationError):
		studio_draft.apply_patch_to_draft(payload(OPS))
	page.save_draft.assert_not_called()


def test_adapter_rejects_standard_page_and_permission(draft):
	page, app = draft
	page.is_standard = 1
	with pytest.raises(ContractError):
		studio_draft.preview_patch(payload(OPS))
	page.is_standard = 0
	app.check_permission.side_effect = frappe.PermissionError
	with pytest.raises(frappe.PermissionError):
		studio_draft.preview_patch(payload(OPS))
	page.save_draft.assert_not_called()


@pytest.mark.parametrize(
	"bad",
	[
		payload(OPS, extra=1),
		payload(OPS, version=2),
		payload(OPS, known_modified=""),
		payload([{"op": "set_prop", "target": "root", "prop": "script", "value": "x"}]),
		payload([{"op": "set_style", "target": "root", "style": {"color": "#fff"}}]),
		payload([{"op": "set_text", "target": "TextBlock-c3d4", "text": "<script>x</script>"}]),
		payload([{"op": "remove", "target": "root"}]),
	],
)
def test_adapter_rejects_bad_payloads(draft, bad):
	page, _ = draft
	with pytest.raises(ContractError):
		studio_draft.apply_patch_to_draft(bad)
	page.save_draft.assert_not_called()


def request(ops=OPS, **action):
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "canvas-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/studio/internal_tools/dashboard",
			"doctype": "Studio Page",
			"docname": "dashboard",
			"modified": REVISION,
		},
		"action": {
			"version": 1,
			"kind": "studio_draft_patch",
			"target": {"doctype": "Studio Page", "docname": "dashboard"},
			"context_id": "canvas-1",
			"expected_revision": REVISION,
			"idempotency_key": "patch-request-1",
			"args": {"app_name": "internal_tools", "ops": ops},
			**action,
		},
	}


@pytest.fixture
def boundary(monkeypatch, draft):
	def throw(message, error):
		raise error(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(site=SITE, request=None),
		throw=throw,
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
	)
	monkeypatch.setattr(api, "frappe", server)
	monkeypatch.setattr(api, "_require_studio_patch_policy", lambda: 4)
	issued = Mock(return_value="x" * 43)
	monkeypatch.setattr(api.action_claims, "issue_approval", issued)
	return issued


def test_propose_returns_diff_and_issues_approval(boundary):
	review = api.propose_studio_patch(json.dumps(request()))
	assert review["approval_id"] == "x" * 43
	assert review["diff"][0] == {
		"op": "set_text",
		"target": "TextBlock-c3d4",
		"path": "componentProps.text",
		"before": "Current overview",
		"after": "Daily overview",
	}
	boundary.assert_called_once()


def test_propose_rejects_wrong_kind_extra_args_and_context_mismatch(boundary):
	for mutate in (
		lambda r: r["action"].update(kind="studio_draft_text"),
		lambda r: r["action"]["args"].update(text="x"),
		lambda r: r["context"].update(modified="2020-01-01 00:00:00"),
		lambda r: r["context"].update(user="other@example.test"),
	):
		req = request()
		mutate(req)
		with pytest.raises((frappe.ValidationError, frappe.PermissionError)):
			api.propose_studio_patch(req)
	boundary.assert_not_called()


def test_propose_rejects_unsafe_op_with_no_approval(boundary):
	with pytest.raises(frappe.ValidationError):
		api.propose_studio_patch(request([{"op": "set_prop", "target": "root", "prop": "script", "value": "x"}]))
	boundary.assert_not_called()


def test_confirm_requires_dedicated_post_endpoint(boundary):
	with pytest.raises(frappe.PermissionError):
		api.confirm_studio_patch({**request(), "approval_id": "x" * 43})


def test_confirm_claims_then_applies(boundary, monkeypatch, draft):
	page, _ = draft
	api.frappe.local.request = SimpleNamespace(method="POST", path=f"/api/method/{api.__name__}.confirm_studio_patch")
	claim = Mock()
	monkeypatch.setattr(api.action_claims, "claim_approval", claim)
	monkeypatch.setattr(api.action_claims, "recorded_outcome", lambda approval_id: nullcontext())
	result = api.confirm_studio_patch({**request(), "approval_id": "x" * 43})
	claim.assert_called_once()
	assert result["draft_only"] is True
	page.save_draft.assert_called_once()


def test_action_kind_registered_and_tools_declared():
	from huf.ai.deskai import action_registry
	from huf.ai.deskai.tools import declarations

	spec = action_registry.get("studio_draft_patch")
	assert spec.requires_confirmation is True
	names = {t["tool_name"]: t for t in declarations.DESKAI_TOOLS}
	assert names["deskai_read_studio_page"]["side_effect"] == "read"
	assert names["deskai_propose_studio_patch"]["side_effect"] == "write"
