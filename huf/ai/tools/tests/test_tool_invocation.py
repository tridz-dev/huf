"""Tests for huf.ai.tools.invocation (T-10).

The module under test is imported normally (``from huf.ai.tools import invocation``) so this
suite exercises the real ``sdk_tools``/``tool_types`` wiring on both a real Frappe bench and
standalone. Frappe itself is never mutated globally: each test patches the ``frappe`` name
*on the module under test* (``patch.object(tool_invocation, "frappe", <double>)``), scoped to
that test via ``setUp``/``addCleanup``, using a plain hand-written double rather than a
MagicMock -- so the same test proves the same thing whether frappe is the real bench package
or not. This mirrors the pattern in ``huf.ai.graph.tests.test_graph_permissions``
(``_FrappeDouble`` / ``TestAuthorizeToolCallI1Intersection``).

The only sys.modules surgery in this file is a narrow, standalone-only stub that makes ``huf``
(and its transitive ``import frappe`` at module-load time, e.g. in ``huf.ai.tools.registry``)
importable without a real bench. On a real bench 'frappe' already has a ``__file__`` and this
stub is a no-op. Run with either:

    python -m unittest huf.ai.tests.test_tool_invocation -v
    pytest huf/ai/tests/test_tool_invocation.py -v

Covers the security fixes T-10 exists to make (seam audit F-21 / invariant I1): the
ignore_permissions strip is unconditional, the guest/mutating-type gate applies uniformly to
real Agent Tool Function docs AND to the bare alias fallback, and the guest-doctype-pin
refusal path is preserved. Also covers what must be preserved byte-for-byte: signature-aware
argument filtering, _merge_run_context's blank-string-counts-as-absent semantics, and the
extra_args overwrite-vs-setdefault standardization documented in
tool_invocation.build_extra_args.
"""

import asyncio
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _install_standalone_frappe_stub():
	"""Make ``huf`` importable without a real Frappe bench.

	``huf/__init__.py`` does an unconditional ``import frappe``, and ``huf.ai.tools.types``
	pulls in ``huf.ai.tools.registry``, which does ``import frappe`` / ``from frappe import
	_`` / ``from frappe.utils import now_datetime`` at module load time. On a real bench
	'frappe' is already the genuine package (has a ``__file__``); never touch that. This
	stub only exists for the frappe-free local/CI path.
	"""
	existing = sys.modules.get("frappe")
	if existing is not None and hasattr(existing, "__file__"):
		return

	fake = MagicMock(name="frappe")
	fake.PermissionError = PermissionError
	fake._ = lambda msg, *a, **k: msg
	fake.whitelist = lambda *a, **k: (lambda f: f)

	fake_utils = types.ModuleType("frappe.utils")
	fake_utils.now_datetime = lambda: None
	fake.utils = fake_utils

	sys.modules["frappe"] = fake
	sys.modules["frappe.utils"] = fake_utils


_install_standalone_frappe_stub()

from huf.ai.tools import call_telemetry, invocation as ti  # noqa: E402 -- must follow the stub install above


class _FakeSession:
	def __init__(self, user="Administrator"):
		self.user = user


class _FakeDB:
	"""Minimal frappe.db stand-in: a dict of {(doctype, key_tuple): row}."""

	def __init__(self):
		self.tool_function_rows: dict[str, dict] = {}
		self.mcp_rows: dict[str, str] = {}

	def get_value(self, doctype, filters, fields=None, as_dict=False):
		if doctype == "Agent Tool Function":
			tool_name = filters.get("tool_name") if isinstance(filters, dict) else filters
			row = self.tool_function_rows.get(tool_name)
			if not row:
				return None
			if as_dict:
				return dict(row)
			return tuple(row.get(f) for f in fields)
		if doctype == "MCP Server Tool":
			tool_name = filters.get("tool_name") if isinstance(filters, dict) else filters
			return self.mcp_rows.get(tool_name)
		return None


class _FakeDoc:
	"""Minimal frappe.get_doc({...}) stand-in that records insert/update/save."""

	def __init__(self, data):
		self.data = dict(data)
		self.inserted_with = None
		self.saved_with_update = None

	def insert(self, ignore_permissions=False):
		self.inserted_with = {"ignore_permissions": ignore_permissions}
		return self

	def update(self, values):
		self.data.update(values)
		return self

	def save(self, ignore_permissions=False):
		self.saved_with_update = dict(self.data)
		return self


def _exception_class(name):
	"""The real frappe exception on a bench; a local one under the frappe-free stub."""
	real = getattr(sys.modules["frappe"], name, None)
	return real if isinstance(real, type) else type(name, (Exception,), {})


class _ToolInvocationFrappeDouble:
	"""Minimal stand-in for the ``frappe`` module as ``huf/ai/tools/invocation.py`` uses it.

	Deliberately a plain object, not a MagicMock: it behaves the same with or without a
	bench, so tests built against it prove the same thing in both environments.
	"""

	# The role check's except clause and a missing row use frappe's exception classes.
	PermissionError = _exception_class("PermissionError")
	DoesNotExistError = _exception_class("DoesNotExistError")

	def __init__(self, user="Administrator"):
		self.session = _FakeSession(user)
		self.db = _FakeDB()
		self.docs: list[_FakeDoc] = []

	def get_cached_doc(self, doctype, name):
		# Like frappe: a name with no stored row raises, it is never invented.
		for row in self.db.tool_function_rows.values():
			if doctype == "Agent Tool Function" and row.get("name") == name:
				return SimpleNamespace(**row)
		raise self.DoesNotExistError(name)

	def get_doc(self, data):
		doc = _FakeDoc(data)
		self.docs.append(doc)
		return doc

	def get_traceback(self):
		return ""


def _run(coro):
	return asyncio.run(coro)


class _FrappeDoubleTestCase(unittest.TestCase):
	"""Base class that patches ``tool_invocation.frappe`` with a fresh double per test."""

	def setUp(self):
		super().setUp()
		self.frappe = _ToolInvocationFrappeDouble()
		patcher = patch.object(ti, "frappe", self.frappe)
		patcher.start()
		self.addCleanup(patcher.stop)
		# Telemetry helpers live in huf.ai.tools.call_telemetry and import frappe themselves.
		telemetry_patcher = patch.object(call_telemetry, "frappe", self.frappe)
		telemetry_patcher.start()
		self.addCleanup(telemetry_patcher.stop)
		# Many tests below assign ``ti.get_function_from_name`` directly; restore it for every
		# subclass so a stub handler can never leak into later tests that run real tools.
		self.addCleanup(setattr, ti, "get_function_from_name", ti.get_function_from_name)


class ResolveToolDocTests(_FrappeDoubleTestCase):
	def test_resolves_real_agent_tool_function(self):
		self.frappe.db.tool_function_rows["my_tool"] = {
			"name": "ATF-00042",
			"tool_name": "my_tool",
			"types": "Get Document",
			"function_path": None,
			"reference_doctype": "Task",
			"agent": None,
			"function_name": None,
			"allowed_for_guest": 0,
			"blocking": 0,
			"base_url": None,
		}
		doc = ti.resolve_tool_doc("my_tool")
		self.assertEqual(doc["types"], "Get Document")
		self.assertEqual(doc["reference_doctype"], "Task")

	def test_falls_back_to_standard_alias(self):
		doc = ti.resolve_tool_doc("delete_document")
		self.assertIsNotNone(doc)
		self.assertEqual(doc["types"], "Delete Document")
		# F-21: the alias doc must carry no pin and no guest allowance --
		# nothing for the permission gate to trust.
		self.assertIsNone(doc["reference_doctype"])
		self.assertFalse(doc["allowed_for_guest"])

	def test_unknown_tool_name_resolves_to_none(self):
		self.assertIsNone(ti.resolve_tool_doc("not_a_real_tool"))

	def test_real_doc_takes_priority_over_alias_name(self):
		# A real Agent Tool Function named e.g. "get_document" (matching an
		# alias name) must resolve to the real doc's fields, not the
		# synthetic alias -- the alias is only a fallback.
		self.frappe.db.tool_function_rows["get_document"] = {
			"name": "ATF-00099",
			"tool_name": "get_document",
			"types": "Get Document",
			"function_path": None,
			"reference_doctype": "Contact",
			"agent": None,
			"function_name": None,
			"allowed_for_guest": 1,
			"blocking": 0,
			"base_url": None,
		}
		doc = ti.resolve_tool_doc("get_document")
		self.assertEqual(doc["reference_doctype"], "Contact")
		self.assertTrue(doc["allowed_for_guest"])


class ResolveFunctionPathTests(unittest.TestCase):
	def test_static_map_covers_all_27_types(self):
		# All types the seam audit's §1 documents A (sdk_tools) resolving,
		# now available uniformly through the shared map -- including the
		# five memory types B never had (Save/Search/Get/Archive Memory
		# Record, Promote Memory to Knowledge).
		for tool_type, expected_path in ti.TYPE_TO_FUNCTION_PATH.items():
			self.assertEqual(
				ti.resolve_function_path({"types": tool_type}), expected_path
			)

	def test_custom_function_uses_doc_function_path(self):
		path = ti.resolve_function_path({"types": "Custom Function", "function_path": "a.b.c"})
		self.assertEqual(path, "a.b.c")

	def test_client_side_tool_requires_function_name(self):
		self.assertIsNone(
			ti.resolve_function_path({"types": "Client Side Tool", "function_name": None})
		)
		self.assertEqual(
			ti.resolve_function_path({"types": "Client Side Tool", "function_name": "doThing"}),
			ti.CLIENT_SIDE_TOOL_FUNCTION_PATH,
		)

	def test_unknown_type_resolves_to_none(self):
		self.assertIsNone(ti.resolve_function_path({"types": "Not A Real Type"}))


class BuildExtraArgsTests(unittest.TestCase):
	def test_reference_doctype_pin(self):
		extra = ti.build_extra_args({"types": "Get List", "reference_doctype": "Task"})
		self.assertEqual(extra, {"reference_doctype": "Task"})

	def test_attach_file_to_document_pin(self):
		extra = ti.build_extra_args({"types": "Attach File to Document", "reference_doctype": "Task"})
		self.assertEqual(extra, {"reference_doctype": "Task"})

	def test_no_pin_when_reference_doctype_blank(self):
		extra = ti.build_extra_args({"types": "Get List", "reference_doctype": None})
		self.assertEqual(extra, {})

	def test_run_agent_target(self):
		extra = ti.build_extra_args({"types": "Run Agent", "agent": "Support Bot"})
		self.assertEqual(extra, {"target_agent_name": "Support Bot"})

	def test_client_side_tool_function_name(self):
		extra = ti.build_extra_args({"types": "Client Side Tool", "function_name": "doThing"})
		self.assertEqual(extra, {"function_name": "doThing"})

	def test_get_post_uses_friendly_tool_name_not_docname(self):
		# Seam audit §2: the old B-side bug used tool_doc["name"] (the
		# Frappe docname for a real doc lookup) instead of the friendly
		# tool_name. This resolver always uses tool_name.
		extra = ti.build_extra_args({"types": "GET", "tool_name": "weather_lookup", "name": "ATF-00007"})
		self.assertEqual(extra, {"tool_name": "weather_lookup"})

	def test_get_post_falls_back_to_name_for_alias_docs(self):
		# The synthetic alias doc has no separate docname; tool_name IS name.
		extra = ti.build_extra_args({"types": "POST", "tool_name": "webhook_call", "name": "webhook_call"})
		self.assertEqual(extra, {"tool_name": "webhook_call"})


class CheckToolPermissionTests(_FrappeDoubleTestCase):
	def test_non_guest_always_allowed(self):
		self.frappe.session.user = "Administrator"
		result = ti.check_tool_permission("Delete Document", allowed_for_guest=False)
		self.assertTrue(result["allowed"])

	def test_guest_blocked_from_mutating_type(self):
		self.frappe.session.user = "Guest"
		result = ti.check_tool_permission("Delete Document", allowed_for_guest=False)
		self.assertFalse(result["allowed"])
		self.assertIn("Guest users cannot use", result["error"])

	def test_guest_allowed_when_explicitly_permitted(self):
		self.frappe.session.user = "Guest"
		result = ti.check_tool_permission("Delete Document", allowed_for_guest=True)
		self.assertTrue(result["allowed"])

	def test_guest_allowed_for_non_mutating_type_by_default(self):
		self.frappe.session.user = "Guest"
		result = ti.check_tool_permission("Get Document", allowed_for_guest=False)
		self.assertTrue(result["allowed"])


class InvokeToolSecurityTests(_FrappeDoubleTestCase):
	"""The core of T-10: closing F-21 structurally, for both a real Agent
	Tool Function doc and the bare-name alias path.
	"""

	def setUp(self):
		super().setUp()
		# A fake handler module reachable via get_function_from_name's
		# module-import mechanism would require a real importable module;
		# instead we monkeypatch tool_invocation.get_function_from_name
		# directly, since it is a thin re-export by design.
		self._orig_get_function = ti.get_function_from_name
		self.addCleanup(setattr, ti, "get_function_from_name", self._orig_get_function)

	def _register_tool(self, tool_name, types, reference_doctype=None, allowed_for_guest=0):
		self.frappe.db.tool_function_rows[tool_name] = {
			"name": f"ATF-{tool_name}",
			"tool_name": tool_name,
			"types": types,
			"function_path": None,
			"reference_doctype": reference_doctype,
			"agent": None,
			"function_name": None,
			"allowed_for_guest": allowed_for_guest,
			"blocking": 0,
			"base_url": None,
		}

	def test_ignore_permissions_is_always_stripped(self):
		captured = {}

		def fake_handler(**kwargs):
			captured.update(kwargs)
			return {"ok": True}

		ti.get_function_from_name = lambda path, tool_type=None: fake_handler
		self._register_tool("dangerous_tool", "Update Document", reference_doctype="Task")

		result = _run(ti.invoke_tool(
			"dangerous_tool",
			{"name": "TASK-0001", "ignore_permissions": True},
		))

		self.assertTrue(result.success)
		self.assertNotIn("ignore_permissions", captured)

	def test_ignore_permissions_stripped_via_alias_path_too(self):
		# F-21's exact live gap: a caller reaching a mutating built-in by
		# bare name with no backing Agent Tool Function document at all.
		captured = {}

		def fake_handler(**kwargs):
			captured.update(kwargs)
			return {"ok": True}

		ti.get_function_from_name = lambda path, tool_type=None: fake_handler
		self.frappe.session.user = "Administrator"

		result = _run(ti.invoke_tool(
			"delete_document",
			{"doctype": "Task", "name": "TASK-0001", "ignore_permissions": True},
		))

		self.assertTrue(result.success)
		self.assertNotIn("ignore_permissions", captured)

	def test_guest_blocked_from_mutating_alias_with_no_backing_doc(self):
		ti.get_function_from_name = lambda path, tool_type=None: (lambda **kw: {"ok": True})
		self.frappe.session.user = "Guest"

		result = _run(ti.invoke_tool("delete_document", {"name": "TASK-0001"}))

		self.assertFalse(result.success)
		self.assertTrue(result.denied)

	def test_guest_pinned_type_without_pin_is_refused(self):
		ti.get_function_from_name = lambda path, tool_type=None: (lambda **kw: {"ok": True})
		self._register_tool("open_lookup", "Get Document", reference_doctype=None, allowed_for_guest=1)
		self.frappe.session.user = "Guest"

		result = _run(ti.invoke_tool("open_lookup", {"name": "TASK-0001"}))

		self.assertFalse(result.success)
		self.assertTrue(result.denied)
		self.assertIn("no fixed target doctype", result.error)

	def test_guest_pinned_type_with_pin_sets_sanctioned_bypass(self):
		captured = {}

		def fake_handler(**kwargs):
			captured.update(kwargs)
			return {"ok": True}

		ti.get_function_from_name = lambda path, tool_type=None: fake_handler
		self._register_tool("public_faq", "Get Document", reference_doctype="FAQ", allowed_for_guest=1)
		self.frappe.session.user = "Guest"

		result = _run(ti.invoke_tool("public_faq", {"name": "FAQ-1"}))

		self.assertTrue(result.success)
		# The ONE sanctioned bypass, set by the service itself post-strip --
		# never accepted verbatim from the caller.
		self.assertTrue(captured.get("ignore_permissions"))
		self.assertEqual(captured.get("reference_doctype"), "FAQ")

	def test_extra_args_pin_overwrites_caller_supplied_value(self):
		# Standardized on overwrite semantics (seam audit §2): a caller
		# cannot override a pinned reference_doctype by supplying their own.
		captured = {}

		def fake_handler(**kwargs):
			captured.update(kwargs)
			return {"ok": True}

		ti.get_function_from_name = lambda path, tool_type=None: fake_handler
		self._register_tool("pinned_tool", "Get List", reference_doctype="Task")

		_run(ti.invoke_tool("pinned_tool", {"reference_doctype": "User"}))

		self.assertEqual(captured.get("reference_doctype"), "Task")


class SignatureFilteringTests(_FrappeDoubleTestCase):
	"""Preserved byte-for-byte: filter to declared params unless the handler
	accepts **kwargs.
	"""

	def test_filters_to_declared_params(self):
		captured = {}

		def fake_handler(name, reference_doctype):
			captured["kwargs"] = {"name": name, "reference_doctype": reference_doctype}
			return {"ok": True}

		ti.get_function_from_name = lambda path, tool_type=None: fake_handler
		self.frappe.db.tool_function_rows["strict_tool"] = {
			"name": "ATF-strict", "tool_name": "strict_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": "Task", "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		result = _run(ti.invoke_tool(
			"strict_tool", {"name": "TASK-1", "extra_unrelated_key": "dropped"}
		))

		self.assertTrue(result.success)
		self.assertNotIn("extra_unrelated_key", captured["kwargs"])

	def test_passes_everything_when_handler_accepts_kwargs(self):
		captured = {}

		def fake_handler(**kwargs):
			captured.update(kwargs)
			return {"ok": True}

		ti.get_function_from_name = lambda path, tool_type=None: fake_handler
		self.frappe.db.tool_function_rows["loose_tool"] = {
			"name": "ATF-loose", "tool_name": "loose_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": None, "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		_run(ti.invoke_tool("loose_tool", {"name": "TASK-1", "whatever": "kept"}))

		self.assertIn("whatever", captured)


class MergeRunContextTests(unittest.TestCase):
	"""_merge_run_context: preserved byte-for-byte, including the
	blank-string-counts-as-absent semantics documented in sdk_tools.py's
	original docstring (a real production incident).
	"""

	def test_blank_string_is_overwritten_by_run_context(self):
		args = {"conversation_id": ""}
		ctx = ti.RunContext(conversation_id="CONV-real-id")
		ti._merge_run_context(args, ctx)
		self.assertEqual(args["conversation_id"], "CONV-real-id")

	def test_explicit_non_blank_value_wins(self):
		args = {"conversation_id": "CONV-caller-chosen"}
		ctx = ti.RunContext(conversation_id="CONV-context")
		ti._merge_run_context(args, ctx)
		self.assertEqual(args["conversation_id"], "CONV-caller-chosen")

	def test_call_id_overwrites_model_value_only_when_context_has_one(self):
		# The model must not choose the id (ae4d8ebe0): a context call_id wins...
		args = {"call_id": "model-chosen"}
		ti._merge_run_context(args, ti.RunContext(call_id="from-ctx"))
		self.assertEqual(args["call_id"], "from-ctx")
		# ...and without a context call_id the caller's value is left alone.
		args = {"call_id": "already-set"}
		ti._merge_run_context(args, ti.RunContext())
		self.assertEqual(args["call_id"], "already-set")


class TelemetryTests(_FrappeDoubleTestCase):
	"""GT-05/I5: telemetry owned by the service, opt-in per call so the
	LLM path (which already has its own, elsewhere) doesn't get doubled.
	"""

	def test_telemetry_off_by_default_creates_no_doc(self):
		ti.get_function_from_name = lambda path, tool_type=None: (lambda **kw: {"ok": True})
		self.frappe.db.tool_function_rows["quiet_tool"] = {
			"name": "ATF-quiet", "tool_name": "quiet_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": None, "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		_run(ti.invoke_tool("quiet_tool", {"name": "X"}))

		self.assertEqual(len(self.frappe.docs), 0)

	def test_telemetry_on_creates_started_then_finalizes_completed(self):
		ti.get_function_from_name = lambda path, tool_type=None: (lambda **kw: {"value": 42})
		self.frappe.db.tool_function_rows["loud_tool"] = {
			"name": "ATF-loud", "tool_name": "loud_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": None, "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		ctx = ti.RunContext(conversation_id="CONV-1", agent_run_id="RUN-1")
		result = _run(ti.invoke_tool("loud_tool", {"name": "X"}, ctx=ctx, telemetry=True))

		self.assertTrue(result.success)
		self.assertEqual(len(self.frappe.docs), 1)
		doc = self.frappe.docs[0]
		self.assertEqual(doc.inserted_with, {"ignore_permissions": True})
		self.assertEqual(doc.data["status"], "Completed")
		self.assertEqual(doc.data["agent_run"], "RUN-1")
		self.assertEqual(doc.data["conversation"], "CONV-1")
		self.assertTrue(doc.data["call_id"].startswith("call_"))

	def test_telemetry_marks_failed_on_handler_error(self):
		def raising_handler(**kwargs):
			raise ValueError("boom")

		ti.get_function_from_name = lambda path, tool_type=None: raising_handler
		self.frappe.db.tool_function_rows["failing_tool"] = {
			"name": "ATF-fail", "tool_name": "failing_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": None, "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		result = _run(ti.invoke_tool("failing_tool", {"name": "X"}, telemetry=True))

		self.assertFalse(result.success)
		self.assertEqual(self.frappe.docs[0].data["status"], "Failed")
		self.assertIn("boom", self.frappe.docs[0].data["error_message"])


class InvokeToolSyncTests(_FrappeDoubleTestCase):
	"""flow_tool_executor's use case: a synchronous caller, no ambient
	event loop, no per-call new_event_loop hazard (seam audit §3).
	"""

	def test_sync_wrapper_runs_to_completion(self):
		ti.get_function_from_name = lambda path, tool_type=None: (lambda **kw: {"value": 1})
		self.frappe.db.tool_function_rows["sync_tool"] = {
			"name": "ATF-sync", "tool_name": "sync_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": None, "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		result = ti.invoke_tool_sync("sync_tool", {"name": "X"})

		self.assertTrue(result.success)
		self.assertEqual(result.result, {"value": 1})

	def test_sync_wrapper_awaits_coroutine_handlers(self):
		async def async_handler(**kwargs):
			return {"async": True}

		ti.get_function_from_name = lambda path, tool_type=None: async_handler
		self.frappe.db.tool_function_rows["async_tool"] = {
			"name": "ATF-async", "tool_name": "async_tool", "types": "Get Document",
			"function_path": None, "reference_doctype": None, "agent": None,
			"function_name": None, "allowed_for_guest": 0, "blocking": 0, "base_url": None,
		}

		result = ti.invoke_tool_sync("async_tool", {"name": "X"})

		self.assertTrue(result.success)
		self.assertEqual(result.result, {"async": True})


class ToolResultAsDictTests(unittest.TestCase):
	def test_success_shape(self):
		r = ti.ToolResult(success=True, result={"a": 1})
		self.assertEqual(r.as_dict(), {"success": True, "result": {"a": 1}})

	def test_failure_shape(self):
		r = ti.ToolResult(success=False, error="nope")
		self.assertEqual(r.as_dict(), {"success": False, "error": "nope"})

	def test_denied_shape(self):
		r = ti.ToolResult(success=False, error="nope", denied=True)
		self.assertEqual(r.as_dict(), {"success": False, "error": "nope", "denied": True})


if __name__ == "__main__":
	unittest.main()
