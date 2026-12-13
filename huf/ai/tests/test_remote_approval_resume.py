"""Approve-and-resume of gated remote-site writes through Agent Tool Confirmation (RFS-082). Mocked; no DB, no network."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from huf.ai import tool_confirmation as tc
from huf.ai.remote_site import approval, binding, policy

SERVER = "S1"
ARGS = {"doctype": "Customer", "name": "C-1", "data": {"customer_name": "X"}}
FP = policy.binding_fingerprint("CRED", "https://r.example/api/v2/mcp", "read_write", 1, "Customer")


def _bound(**over):
	return {**policy.bound_call(SERVER, "update_document", ARGS, "CRED", FP), **over}


def _doc(stored=None, **over):
	stored = _bound() if stored is None else stored
	values = {
		"name": "ATC-1",
		"user": "u@example.com",
		"agent": "AG",
		"tool": policy.approval_tool_name(stored.get("tool", "update_document")),
		"raw_args": json.dumps(stored),
		"state": "approved",
		"result": "",
	}
	values.update(over)
	return SimpleNamespace(**values)


def test_count_documents_is_read_only_and_ungated():
	assert "count_documents" in policy.READ_ONLY_TOOLS
	assert not policy.is_write_tool("count_documents")
	assert not policy.requires_approval("count_documents")
	assert policy.filter_tools_for_binding(["count_documents", "update_document"], "read_only") == ["count_documents"]
	for tool in ("search_doctypes", "get_doctype_schema", "search_methods", "list_document_methods",
		"list_documents", "get_document", "run_report"):
		assert tool in policy.READ_ONLY_TOOLS
	assert policy.is_write_tool("some_new_tool")


def test_fingerprint_changes_with_binding():
	assert FP == policy.binding_fingerprint("CRED", "https://r.example/api/v2/mcp", "read_write", 1, "customer")
	assert FP != policy.binding_fingerprint("CRED", "https://r.example/api/v2/mcp", "read_write", 0, "Customer")
	assert FP != policy.binding_fingerprint("CRED", "https://other.example/api/v2/mcp", "read_write", 1, "Customer")
	assert FP != policy.binding_fingerprint("CRED", "https://r.example/api/v2/mcp", "read_write", 1, "")


@pytest.mark.parametrize("tool", policy.CALL_METHOD_TOOLS)
def test_call_method_never_resumable(tool):
	stored = policy.bound_call(SERVER, tool, {}, "CRED", FP)
	assert policy.check_resume(stored, FP, "CRED")


def test_check_resume_rules():
	assert policy.check_resume(_bound(), FP, "CRED") is None
	assert policy.check_resume(_bound(), FP, "OTHER")
	assert policy.check_resume(_bound(), "changed", "CRED")
	assert policy.check_resume(_bound(), None, None)
	assert policy.check_resume(_bound(), FP, "CRED", bind_error="revoked")
	assert policy.check_resume({}, FP, "CRED")


def _agent():
	return SimpleNamespace(name="AG")


def test_request_created_with_exact_call_instead_of_dead_end():
	with patch.object(binding, "check_call", return_value=None), patch.object(
		binding, "current_binding_fingerprint", return_value=("CRED", FP)
	), patch.object(tc, "park", return_value={"type": "confirmation_request", "state": "pending"}) as park:
		out = json.loads(
			approval.park_call(_agent(), SERVER, "update_document", ARGS, {"agent_run_id": "R", "conversation_id": "C"}, "call_1")
		)
	assert out["type"] == "confirmation_request"
	name, bound, run, conv, agent, call_id = park.call_args.args
	assert name == "remote_site:update_document"
	assert bound == _bound()
	assert (run, conv, agent, call_id) == ("R", "C", "AG", "call_1")


@pytest.mark.parametrize("tool", policy.CALL_METHOD_TOOLS)
def test_call_method_is_never_parked(tool):
	row = SimpleNamespace(tool_mode="read_write", require_write_approval=1, allowed_doctypes="")
	with patch.object(binding, "server_allowed_for_agent", return_value=True), patch.object(
		binding, "get_binding", return_value=row
	), patch.object(tc, "park") as park:
		out = json.loads(approval.park_call(_agent(), SERVER, tool, {}, {}))
	assert out["success"] is False
	park.assert_not_called()


def test_out_of_scope_doctype_is_not_parked():
	row = SimpleNamespace(tool_mode="read_write", require_write_approval=1, allowed_doctypes="Item")
	with patch.object(binding, "server_allowed_for_agent", return_value=True), patch.object(
		binding, "get_binding", return_value=row
	), patch.object(tc, "park") as park:
		out = json.loads(approval.park_call(_agent(), SERVER, "update_document", ARGS, {}))
	assert out["success"] is False
	park.assert_not_called()


def _resume_patches(fingerprint=FP, credential="CRED", allowed=True, access=True):
	return (
		patch.object(approval, "_load_agent", return_value=_agent()),
		patch("huf.ai.agent.access.check_agent_access", return_value=access),
		patch.object(binding, "current_binding_fingerprint", return_value=(credential, fingerprint)),
		patch.object(binding, "server_allowed_for_agent", return_value=allowed),
	)


def _execute(doc, mcp_result=None, **kw):
	mcp = AsyncMock(return_value=mcp_result if mcp_result is not None else {"ok": 1})
	p = _resume_patches(**kw)
	with p[0], p[1], p[2], p[3], patch("huf.ai.mcp_client.execute_mcp_tool", new=mcp):
		return approval.execute(doc, json.loads(doc.raw_args)), mcp


def test_approve_runs_the_exact_stored_call_through_policy_path_once():
	res, mcp = _execute(_doc())
	assert res.success is True
	mcp.assert_awaited_once()
	args, kwargs = mcp.call_args
	assert args == (SERVER, "update_document", ARGS)
	assert kwargs["approved"] is True and kwargs["agent"].name == "AG"


def test_remote_error_result_is_a_failed_execution():
	res, _ = _execute(_doc(), mcp_result={"error": "boom", "success": False, "code": "silent_noop"})
	assert res.success is False


@pytest.mark.parametrize(
	"kw",
	[
		{"fingerprint": "changed"},  # binding edited (mode, doctypes, url, approval flag)
		{"fingerprint": None, "credential": None},  # binding removed
		{"credential": "OTHER"},  # re-pointed to another credential
		{"allowed": False},  # credential revoked / no longer bindable
		{"access": False},  # user lost access to the agent
	],
)
def test_changed_or_revoked_binding_is_refused_and_nothing_runs(kw):
	with pytest.raises(tc.RoleDenied):
		_, mcp = _execute(_doc(), **kw)
	# execute() raised before the call: re-run to inspect the mock
	mcp = AsyncMock()
	p = _resume_patches(**kw)
	with p[0], p[1], p[2], p[3], patch("huf.ai.mcp_client.execute_mcp_tool", new=mcp), pytest.raises(tc.RoleDenied):
		approval.execute(_doc(), _bound())
	mcp.assert_not_awaited()


def test_call_method_row_is_refused_at_decision_and_execution():
	stored = policy.bound_call(SERVER, "call_method", {}, "CRED", FP)
	doc = _doc(stored)
	mcp = AsyncMock()
	p = _resume_patches()
	with p[0], p[1], p[2], p[3], patch("huf.ai.mcp_client.execute_mcp_tool", new=mcp):
		with pytest.raises(tc.RoleDenied):
			approval.recheck(doc, doc.user)
		with pytest.raises(tc.RoleDenied):
			approval.execute(doc, stored)
	mcp.assert_not_awaited()


def _run_approved(doc, executed):
	frappe_stub = MagicMock()
	frappe_stub.get_doc.return_value = doc
	frappe_stub.db.get_value.return_value = "approved"
	doc.save = MagicMock()
	with patch.object(tc, "frappe", frappe_stub), patch("huf.ai.tool_confirmation.hashing._hmac_key", return_value=b"k"), patch.object(
		tc, "_append_followup"
	), patch.object(tc, "_publish"), patch.object(
		tc, "_execute", side_effect=lambda d, a: executed.append(a) or SimpleNamespace(success=True, as_dict=lambda: {})
	):
		tc.run_approved(doc.name, doc.user)


def _hashed(doc):
	with patch("huf.ai.tool_confirmation.hashing._hmac_key", return_value=b"k"):
		doc.args_hash = tc.args_hash(json.loads(doc.raw_args))
	return doc


def test_replay_of_an_already_run_approval_is_refused():
	doc = _hashed(_doc())
	executed = []
	_run_approved(doc, executed)
	assert len(executed) == 1
	assert doc.state == "executed"
	doc.raw_args = json.dumps(_bound())  # a duplicate job sees the row already finished
	_run_approved(doc, executed)
	assert len(executed) == 1


def test_changed_arguments_fail_the_hash_and_never_execute():
	doc = _hashed(_doc())
	tampered = _bound(arguments={**ARGS, "data": {"customer_name": "EVIL"}})
	doc.raw_args = json.dumps(tampered)
	executed = []
	_run_approved(doc, executed)
	assert executed == []
	assert doc.state == "failed"


def test_summary_card_for_remote_row_names_doctype_and_document():
	card = tc.build_summary("remote_site:update_document", _bound(), "u@example.com")
	assert "update document" in card["action"].lower() and "Customer C-1" in card["action"]


def test_assert_decision_allowed_routes_remote_rows_to_remote_recheck():
	from huf.ai.tool_confirmation import mcp_capability

	with patch.object(approval, "recheck") as recheck:
		mcp_capability.assert_decision_allowed(_doc(), "u@example.com", False)
	recheck.assert_called_once()


def _fp(**kw):
	base = dict(
		credential="CRED", server_url="https://r.example/api/v2/mcp", tool_mode="read_write",
		require_write_approval=1, allowed_doctypes="Customer", remote_user="a@x", tier="data",
		key_digest=policy.secret_digest("k", "s"), revoked=0, site_enabled=1, allow_code_reports=0,
	)
	base.update(kw)
	return policy.binding_fingerprint(**base)


@pytest.mark.parametrize(
	"change",
	[
		{"remote_user": "b@x"},
		{"tier": "read_only"},
		{"key_digest": policy.secret_digest("k2", "s")},
		{"revoked": 1},
		{"site_enabled": 0},
		{"server_url": "https://moved.example/api/v2/mcp"},
		{"allow_code_reports": 1},
	],
)
def test_fingerprint_covers_identity_and_site(change):
	assert _fp() == _fp()
	assert _fp() != _fp(**change)


def test_secret_digest_never_contains_the_secret():
	assert "hunter2" not in policy.secret_digest("hunter2", "x") and len(policy.secret_digest("a")) == 64


def test_fingerprint_recomputed_immediately_before_execution():
	calls = []

	def fp(agent, server):
		calls.append(1)
		return ("CRED", FP if len(calls) < 2 else "rotated")  # changes between first check and run

	mcp = AsyncMock()
	with patch.object(approval, "_load_agent", return_value=_agent()), patch(
		"huf.ai.agent.access.check_agent_access", return_value=True
	), patch.object(binding, "current_binding_fingerprint", side_effect=fp), patch.object(
		binding, "server_allowed_for_agent", return_value=True
	), patch("huf.ai.mcp_client.execute_mcp_tool", new=mcp), pytest.raises(tc.RoleDenied):
		approval.execute(_doc(), _bound())
	mcp.assert_not_awaited()
	assert len(calls) >= 2


def test_card_shows_full_arguments_and_oversize_is_refused_not_truncated():
	big = {"doctype": "Note", "name": "N", "data": {"content": "x" * 5000}}
	card = policy.approval_card(policy.bound_call(SERVER, "update_document", big, "CRED", FP))
	assert "x" * 5000 in card["details"]
	assert card["sample"] is None and card["channel"] is None
	huge = {"doctype": "Note", "data": {"content": "x" * 9000}}
	with patch.object(binding, "check_call", return_value=None), patch.object(tc, "park") as park:
		out = json.loads(approval.park_call(_agent(), SERVER, "create_document", huge, {}))
	assert out["success"] is False and "no approval was requested" in out["error"]
	park.assert_not_called()


def test_check_report_type_policy():
	assert policy.check_report_type("Report Builder", "Lead", False) is None
	assert policy.check_report_type("Query Report", "Lead", False)
	assert policy.check_report_type("Script Report", "Lead", True) is None
	assert policy.check_report_type(None, "Lead", True)
	assert policy.check_report_type("Query Report", None, True)


def test_try_panel_grant_covers_exactly_the_parked_remote_call(monkeypatch):
	"""RFS-105: the grant key the Try panel gets for a parked remote write is consumed once by the re-run."""
	import types as _t

	from huf import ai as _ai  # noqa: F401
	from huf.ai import draft_approvals as da
	from huf.ai.remote_site import approval

	bound = _bound()
	monkeypatch.setattr(approval.binding, "current_binding_fingerprint", lambda a, s: (bound["credential"], bound["binding"]))
	key = da.grant_key("remote_site:" + bound["tool"], bound)
	fake = _t.SimpleNamespace(
		store={},
		make_key=lambda k, shared=False: k,
		set=lambda k, v, ex=None: fake.store.__setitem__(k, v),
		getdel=lambda k: fake.store.pop(k, None),
	)
	monkeypatch.setattr(da, "_cache", lambda: fake)
	nonce = da.issue_nonce(key)
	da.set_grants("RUN1", [{"tool": "remote_site:" + bound["tool"], "grant_key": key, "nonce": nonce}])
	try:
		ctx = {"agent_run_id": "RUN1"}
		args = bound["arguments"]
		assert approval.consume_draft_grant(None, bound["server"], bound["tool"], args, ctx) is True
		assert approval.consume_draft_grant(None, bound["server"], bound["tool"], args, ctx) is False  # once
	finally:
		da.clear_grants()


def test_secret_digest_is_keyed_not_plain_sha256():
	import hashlib

	with patch("huf.ai.tool_confirmation.hashing._hmac_key", return_value=b"k1"):
		a = policy.secret_digest("s3cret")
	with patch("huf.ai.tool_confirmation.hashing._hmac_key", return_value=b"k2"):
		b = policy.secret_digest("s3cret")
	plain = hashlib.sha256(b"\x00s3cret").hexdigest()
	assert a != b and a != plain and b != plain


def test_row_parked_with_old_unkeyed_fingerprint_is_refused_at_resume(monkeypatch):
	"""A row whose binding fingerprint used a plain sha256 key digest (before the keyed digest) fails closed."""
	import hashlib

	from huf.ai.tool_confirmation import hashing

	monkeypatch.setattr(hashing, "_hmac_key", lambda: b"site-key")
	url = "https://r.example/api/v2/mcp"
	unkeyed = hashlib.sha256(b"key\x00secret").hexdigest()
	old_fp = policy.binding_fingerprint("CRED", url, "read_write", 1, "Customer", key_digest=unkeyed)
	new_fp = policy.binding_fingerprint(
		"CRED", url, "read_write", 1, "Customer", key_digest=policy.secret_digest("key", "secret")
	)
	assert old_fp != new_fp
	stored = policy.bound_call(SERVER, "update_document", ARGS, "CRED", old_fp)
	assert "changed" in policy.check_resume(stored, new_fp, "CRED")
	assert policy.check_resume(policy.bound_call(SERVER, "update_document", ARGS, "CRED", new_fp), new_fp, "CRED") is None


def test_key_digests_are_keyed_and_match_header_forms():
	from huf.ai.remote_site import binding_guards as bg

	with patch("huf.ai.tool_confirmation.hashing._hmac_key", return_value=b"k1"):
		forms = bg._key_digests("key", "secret")
		assert bg._any_match({bg._header_digest("Bearer key:secret ")}, forms)
		assert not bg._any_match({bg._header_digest("Bearer other:secret")}, forms)
	with patch("huf.ai.tool_confirmation.hashing._hmac_key", return_value=b"k2"):
		assert not bg._any_match(forms, bg._key_digests("key", "secret"))
