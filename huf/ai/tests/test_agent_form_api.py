# Track-Item: AF-1
"""Stubbed unit tests for huf.ai.agent.agent_form_api (no real bench).

frappe is replaced with a MagicMock for the duration of each module load; the
module under test is loaded from its file path.  ``apply_draft_overrides`` is
lives in agent_form_api so integration.py (too heavy to import) can share it.
"""

import importlib.util
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))  # .../huf


class _PermErr(Exception):
    pass


class _DneErr(Exception):
    pass


class _ValErr(Exception):
    pass


def _fake_frappe(roles=("System Manager",), user="u@x.com"):
    f = types.SimpleNamespace()
    f._ = lambda s, *a, **k: s
    f.PermissionError = _PermErr
    f.ValidationError = _ValErr
    f.DoesNotExistError = _DneErr

    def _throw(msg, exc=Exception, *a, **k):
        raise exc(msg)

    f.throw = _throw
    f.session = types.SimpleNamespace(user=user)
    f.get_roles = lambda u=None: list(roles)
    f.db = MagicMock()
    f.get_all = MagicMock(return_value=[])
    f.get_doc = MagicMock()
    f.parse_json = lambda s: __import__("json").loads(s)
    f.has_permission = MagicMock(return_value=True)
    f.cache = MagicMock()
    f.cache.incrby.return_value = 1
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    return f


def _load(frappe_stub):
    perms = types.ModuleType("huf.permissions")
    perms.has_capability = MagicMock(return_value=True)
    rl = types.ModuleType("frappe.rate_limiter")
    rl.rate_limit = lambda **kw: (lambda fn: fn)
    mods = {"frappe": frappe_stub, "huf.permissions": perms, "frappe.rate_limiter": rl}
    with patch.dict(sys.modules, mods):
        for sub in ("overrides", "records"):
            sub_spec = importlib.util.spec_from_file_location(
                f"huf.ai.agent.draft.{sub}", os.path.join(ROOT, "ai", "agent", "draft", f"{sub}.py")
            )
            sub_mod = importlib.util.module_from_spec(sub_spec)
            sys.modules[f"huf.ai.agent.draft.{sub}"] = sub_mod
            sub_spec.loader.exec_module(sub_mod)
        spec = importlib.util.spec_from_file_location(
            "agent_form_api_under_test", os.path.join(ROOT, "ai", "agent", "agent_form_api.py")
        )
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    m._perms = perms
    return m


class WorkspaceDefaultModel(unittest.TestCase):
    def test_returns_saved_default(self):
        f = _fake_frappe()
        f.db.get_single_value.side_effect = lambda dt, fld: {"default_provider": "OpenAI", "default_model": "gpt-x"}[fld]
        f.db.get_value.return_value = "OpenAI"
        self.assertEqual(_load(f).get_workspace_default_model(), {"provider": "OpenAI", "model": "gpt-x"})

    def test_falls_back_to_first_chat_model(self):
        f = _fake_frappe()
        f.db.get_single_value.return_value = None
        f.db.exists.return_value = False
        f.get_all.return_value = [
            {"name": "text-embedding-3", "model_name": "text-embedding-3", "provider": "OpenAI", "modalities": "Embeddings"},
            {"name": "gpt-chat", "model_name": "gpt-chat", "provider": "OpenAI", "modalities": "Text"},
        ]
        self.assertEqual(_load(f).get_workspace_default_model(), {"provider": "OpenAI", "model": "gpt-chat"})

    def test_prefers_connected_huf_inference_when_no_saved_default(self):
        f = _fake_frappe()
        f.db.get_single_value.return_value = None
        f.get_doc.return_value.get_password.return_value = "key"
        f.get_all.return_value = [
            {"name": "anthropic/claude-haiku-4-5", "model_name": "anthropic/claude-haiku-4-5", "provider": "HUF Inference", "modalities": "Text"},
        ]
        self.assertEqual(
            _load(f).get_workspace_default_model(),
            {"provider": "HUF Inference", "model": "anthropic/claude-haiku-4-5"},
        )
        self.assertEqual(f.get_all.call_args.kwargs["filters"], {"provider": "HUF Inference", "disabled": 0})

    def test_disconnected_huf_inference_is_not_preferred(self):
        f = _fake_frappe()
        f.db.get_single_value.return_value = None
        f.get_doc.return_value.get_password.side_effect = _ValErr("Password not found")
        f.get_all.return_value = [
            {"name": "gpt-chat", "model_name": "gpt-chat", "provider": "OpenAI", "modalities": "Text"},
        ]
        self.assertEqual(_load(f).get_workspace_default_model(), {"provider": "OpenAI", "model": "gpt-chat"})

    def test_none_safe_when_no_models(self):
        f = _fake_frappe()
        f.db.get_single_value.return_value = None
        f.db.exists.return_value = False
        self.assertEqual(_load(f).get_workspace_default_model(), {"provider": None, "model": None})

    def test_guest_denied(self):
        f = _fake_frappe(user="Guest")
        with self.assertRaises(_PermErr):
            _load(f).get_workspace_default_model()

    def test_set_requires_system_manager(self):
        f = _fake_frappe(roles=("Huf User",))
        with self.assertRaises(_PermErr):
            _load(f).set_workspace_default_model("OpenAI", "gpt-x")

    def test_set_validates_and_saves(self):
        f = _fake_frappe()
        f.db.get_value.return_value = "OpenAI"
        m = _load(f)
        self.assertEqual(m.set_workspace_default_model(None, "gpt-x"), {"provider": "OpenAI", "model": "gpt-x"})
        f.db.set_single_value.assert_called_once_with(
            "Agent Settings", {"default_provider": "OpenAI", "default_model": "gpt-x"}
        )
        with self.assertRaises(_ValErr):
            m.set_workspace_default_model("Other", "gpt-x")


class DeletePrecheck(unittest.TestCase):
    def _run(self, counts, roles=("System Manager",), can_edit=True):
        f = _fake_frappe(roles=roles)
        doc = MagicMock(owner="o@x.com", disabled=0)
        f.get_doc.return_value = doc
        f.db.count.side_effect = lambda dt, flt=None: counts.get(dt, 0)
        m = _load(f)
        m._perms.has_capability.return_value = can_edit
        with patch.dict(sys.modules, {"huf.permissions": m._perms, "frappe": f}):
            return m.get_agent_delete_precheck("A"), doc

    def test_unlinked_can_delete_no_archive_suggestion(self):
        r, doc = self._run({})
        self.assertTrue(r["can_delete"])
        self.assertFalse(r["suggest_archive"])
        doc.check_permission.assert_called_with("read")

    def test_linked_suggests_archive(self):
        r, _ = self._run({"Agent Conversation": 3, "Agent Run": 5, "Automation": 1})
        self.assertEqual(r["counts"], {"conversations": 3, "runs": 5, "automations": 1, "triggers": 0})
        self.assertTrue(r["suggest_archive"])

    def test_non_admin_cannot_delete(self):
        r, _ = self._run({"Agent Run": 1}, roles=("Huf User",))
        self.assertFalse(r["can_delete"])
        self.assertTrue(r["can_archive"])


class DraftTest(unittest.TestCase):
    def test_requires_write_permission(self):
        f = _fake_frappe()
        doc = MagicMock()
        doc.check_permission.side_effect = _PermErr("no")
        f.get_doc.return_value = doc
        with self.assertRaises(_PermErr):
            _load(f).run_agent_draft_test("A", "hi", {})
        doc.check_permission.assert_called_with("write")

    def test_requires_args(self):
        with self.assertRaises(_ValErr):
            _load(_fake_frappe()).run_agent_draft_test("", "hi")

    def test_overrides_whitelist_and_validation(self):
        f = _fake_frappe()
        f.db.exists.return_value = True
        if True:
            m = _load(f)
            out = m._clean_overrides('{"instructions": "x", "temperature": "0.2", "disabled": 1, "agent_tool": ["t1"]}')
            self.assertEqual(out, {"instructions": "x", "temperature": 0.2, "agent_tool": ["t1"]})
            f.db.exists.return_value = False
            with self.assertRaises(_ValErr):
                m._clean_overrides({"agent_tool": ["nope"]})
            with self.assertRaises(_ValErr):
                m._clean_overrides({"top_p": "abc"})

    def test_apply_draft_overrides_in_memory(self):
        ns = {"apply_draft_overrides": _load(_fake_frappe()).apply_draft_overrides}

        class Row(dict):
            def as_dict(self):
                return dict(self)

            def __getattr__(self, k):
                return self[k]

        class Doc:
            instructions = "old"
            prompt_mode = "Template"
            temperature = 0.7
            top_p = None
            provider = "P"
            model = "M"

            def __init__(self):
                self.rows = [Row(tool="keep", name="r1", idx=1, require_confirmation=1)]
                self.saved = False

            def get(self, k):
                return self.rows

            def set(self, k, v):
                self.rows = list(v)

            def append(self, k, d):
                self.rows.append(Row(d))

            def save(self):
                self.saved = True

        d = Doc()
        ns["apply_draft_overrides"](d, {"instructions": "new", "temperature": 0.2, "agent_tool": ["keep", "added"], "bogus": 1})
        self.assertEqual((d.instructions, d.temperature, d.prompt_mode), ("new", 0.2, "Local"))
        self.assertEqual([r["tool"] for r in d.rows], ["keep", "added"])
        self.assertEqual(d.rows[0].get("require_confirmation"), 1)
        self.assertNotIn("name", d.rows[0])
        self.assertFalse(d.saved)
        self.assertFalse(hasattr(d, "bogus"))




class DraftTestSecurity(unittest.TestCase):
    """Track-Item: SEC-6 / SEC-7."""

    def test_tool_override_requires_read_permission(self):
        f = _fake_frappe()
        f.has_permission = MagicMock(return_value=False)
        with self.assertRaises(_ValErr):
            _load(f)._validate_draft_overrides({"agent_tool": ["secret-tool"]})
        f.has_permission.assert_called_with("Agent Tool Function", "read", "secret-tool")

    def test_model_must_exist_and_match_provider(self):
        f = _fake_frappe()
        f.db.get_value.return_value = None
        with self.assertRaises(_ValErr):
            _load(f)._validate_draft_overrides({"model": "nope"})
        f.db.get_value.return_value = {"provider": "OpenAI", "model_name": "gpt-x", "modalities": "Text"}
        with self.assertRaises(_ValErr):
            _load(f)._validate_draft_overrides({"model": "gpt-x", "provider": "Other"})
        _load(f)._validate_draft_overrides({"model": "gpt-x", "provider": "OpenAI"})

    def test_non_chat_model_rejected(self):
        f = _fake_frappe()
        f.db.get_value.return_value = {"provider": "OpenAI", "model_name": "text-embedding-3", "modalities": "Embeddings"}
        with self.assertRaises(_ValErr):
            _load(f)._validate_draft_overrides({"model": "text-embedding-3"})

    def test_rate_limit_per_user(self):
        f = _fake_frappe()
        f.cache.incrby.return_value = 11
        f.cache.ttl.return_value = 30
        with self.assertRaises(_ValErr):
            _load(f)._check_draft_rate_limit()
        f.cache.incrby.return_value = 10
        _load(f)._check_draft_rate_limit()
        f.cache.get.assert_not_called()

    def test_reserved_run_markers_rejected(self):
        m = _load(_fake_frappe())
        for kwargs in ({"run_kind": "draft_test"}, {"run_kind": "eval"}, {"channel_id": "draft_test"}, {"channel_id": "eval"}):
            with self.assertRaises(_ValErr):
                m.reject_reserved_run_markers(**kwargs)
        m.reject_reserved_run_markers(run_kind="agent", channel_id="api")
        m.reject_reserved_run_markers()

    def test_create_conversation_rejects_reserved_channel(self):
        import ast
        path = os.path.join(os.path.dirname(__file__), "..", "agent", "chat.py")
        tree = ast.parse(open(path).read())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "create_conversation")
        fn.decorator_list = []
        f = _fake_frappe()
        f.get_doc.side_effect = AssertionError("must reject before touching the agent")
        ns = {"frappe": f, "_": lambda s: s, "assert_agent_access": MagicMock(), "ConversationManager": MagicMock(),
              "_host_for_new_conversation": MagicMock()}
        agent_form = _load(f)
        mod = types.ModuleType("huf.ai.agent.agent_form_api")
        mod.reject_reserved_run_markers = agent_form.reject_reserved_run_markers
        exec(compile(ast.Module([fn], []), path, "exec"), ns)
        with patch.dict(sys.modules, {"huf.ai.agent.agent_form_api": mod}):
            for ch in ("draft_test", "eval"):
                with self.assertRaises(_ValErr):
                    ns["create_conversation"]("A", channel=ch)
            ns["ConversationManager"].assert_not_called()

    def _exec_fn(self, relpath, name, f, extra=None):
        import ast
        path = os.path.join(os.path.dirname(__file__), "..", relpath)
        tree = ast.parse(open(path).read())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        fn.decorator_list = []
        agent_form = _load(f)
        mod = types.ModuleType("huf.ai.agent.agent_form_api")
        mod.reject_reserved_run_markers = agent_form.reject_reserved_run_markers
        ns = {"frappe": f, "_": lambda s: s, "ConversationManager": MagicMock(), "json": __import__("json"), "logger": MagicMock()}
        ns.update(extra or {})
        exec(compile(ast.Module([fn], []), path, "exec"), ns)
        return ns, mod

    def test_run_agent_sync_rejects_reserved_markers(self):
        f = _fake_frappe()
        f.get_doc.side_effect = AssertionError("must reject before touching the agent")
        ns, mod = self._exec_fn("agent/integration.py", "run_agent_sync", f, {"_as_bool": bool})
        with patch.dict(sys.modules, {"huf.ai.agent.agent_form_api": mod}):
            for kw in ({"run_kind": "draft_test"}, {"run_kind": "eval"}, {"channel_id": "draft_test"}, {"channel_id": "eval"}):
                with self.assertRaises(_ValErr):
                    ns["run_agent_sync"]("A", "hi", **kw)

    def test_run_agent_sync_chat_rejects_reserved_markers(self):
        f = _fake_frappe()
        f.get_doc.side_effect = AssertionError("must reject before touching the agent")
        ns, mod = self._exec_fn("chat_api.py", "run_agent_sync_chat", f, {"_as_bool": bool})
        with patch.dict(sys.modules, {"huf.ai.agent.agent_form_api": mod}):
            for kw in ({"run_kind": "draft_test"}, {"run_kind": "eval"}, {"channel_id": "draft_test"}, {"channel_id": "eval"}):
                with self.assertRaises(_ValErr):
                    ns["run_agent_sync_chat"]("A", "hi", **kw)

    def test_helpers_run_for_owner_and_jobs_and_reject_foreign(self):
        for name in ("generate_conversation_title", "run_background_summarization"):
            for request, row, perm, runs, denied in (
                (None, None, False, True, False),  # queued job
                (object(), types.SimpleNamespace(agent="A", owner="me"), True, True, False),  # owner
                (object(), types.SimpleNamespace(agent="A", owner="v"), False, False, True),  # foreign
            ):
                f = _fake_frappe()
                f.local = types.SimpleNamespace(request=request)
                f.db.get_value.return_value = row
                f.has_permission.return_value = perm
                f.get_doc.side_effect = RuntimeError("body reached")
                f.log_error = MagicMock()
                f.get_traceback = MagicMock(return_value="")
                ns, _m = self._exec_fn("agent/integration.py", name, f, {"skip_summarization": lambda _conversation: False})
                src = os.path.join(os.path.dirname(__file__), "..", "agent", "integration.py")
                import ast
                tree = ast.parse(open(src).read())
                h = next(n for n in tree.body if getattr(n, "name", "") == "_assert_helper_job_caller")
                exec(compile(ast.Module([h], []), src, "exec"), ns)
                try:
                    ns[name]("CONV", "A")
                except _PermErr:
                    self.assertTrue(denied, name)
                    continue
                except RuntimeError:
                    pass  # helper body reached and hit the stubbed get_doc
                self.assertFalse(denied, name)
                self.assertTrue(f.get_doc.called or f.log_error.called or f.db.get_value.called, name)

    def test_rate_limit_sets_ttl_on_first_hit(self):
        f = _fake_frappe()
        f.cache.incrby.return_value = 1
        _load(f)._check_draft_rate_limit()
        f.cache.expire.assert_called_once()
        self.assertEqual(f.cache.expire.call_args.args[1], 60)

    def test_discard_removes_run_calls_messages_conversation(self):
        f = _fake_frappe()
        f.db.get_value.return_value = "draft_test"
        f.get_all.return_value = ["X1"]
        _load(f)._discard_draft_records("RUN-1", "CONV-1")
        doctypes = [c.args[0] for c in f.db.delete.call_args_list]
        self.assertIn("Agent Tool Call", doctypes)
        self.assertEqual(doctypes.count("Agent Run"), 2)
        self.assertEqual(doctypes[-1], "Agent Conversation")

    def test_discard_spares_non_draft_conversation(self):
        f = _fake_frappe()
        f.db.get_value.return_value = "Chat"
        f.get_all.return_value = ["X1"]
        _load(f)._discard_draft_records("RUN-1", "CONV-1")
        doctypes = [c.args[0] for c in f.db.delete.call_args_list]
        self.assertIn("Agent Run", doctypes)
        self.assertNotIn("Agent Conversation", doctypes)

    def test_discard_tolerates_missing_run(self):
        f = _fake_frappe()
        f.db.get_value.return_value = "draft_test"
        f.get_all.return_value = ["X1"]
        _load(f)._discard_draft_records(None, "CONV-1")
        self.assertEqual(f.db.delete.call_args_list[-1].args[0], "Agent Conversation")


class DraftHardening(unittest.TestCase):
    def test_bad_json_is_validation_error(self):
        with self.assertRaises(_ValErr):
            _load(_fake_frappe())._clean_overrides("{bad")

    def test_temperature_and_top_p_ranges(self):
        m = _load(_fake_frappe())
        for bad in ({"temperature": 5}, {"temperature": -1}, {"top_p": 9}, {"top_p": -0.1}):
            with self.assertRaises(_ValErr):
                m._clean_overrides(bad)
        self.assertEqual(m._clean_overrides({"temperature": 2, "top_p": 1}), {"temperature": 2.0, "top_p": 1.0})

    def test_model_only_override_resolves_provider(self):
        f = _fake_frappe()
        f.db.get_value.return_value = {"provider": "Anthropic", "model_name": "claude-haiku", "modalities": "text"}
        ov = {"model": "claude-haiku"}
        _load(f)._validate_draft_overrides(ov)
        self.assertEqual(ov["provider"], "Anthropic")

    def test_discard_deletes_children_first_in_name_order(self):
        f = _fake_frappe()
        f.db.get_value.return_value = "draft_test"
        f.get_all.return_value = ["b", "a"]
        _load(f)._discard_draft_records("RUN-1", "CONV-1")
        doctypes = [c.args[0] for c in f.db.delete.call_args_list]
        self.assertLess(doctypes.index("Agent Tool Call"), doctypes.index("Agent Run"))
        self.assertEqual(f.db.delete.call_args_list[0].args[1], {"name": ["in", ["a", "b"]]})

    def test_discard_removes_pending_confirmations(self):
        f = _fake_frappe()
        f.db.get_value.return_value = "draft_test"
        f.get_all.return_value = ["ATC-1"]
        _load(f)._discard_draft_records("RUN-1", "CONV-1")
        self.assertIn("Agent Tool Confirmation", [c.args[0] for c in f.db.delete.call_args_list])
        calls = [c for c in f.get_all.call_args_list if c.args[0] == "Agent Tool Confirmation"]
        self.assertEqual(calls[0].kwargs["filters"]["state"], "pending")

    def test_safe_discard_retries_deadlock_then_succeeds(self):
        class Dead(Exception):
            pass
        f = _fake_frappe()
        f.QueryDeadlockError = Dead
        m = _load(f)
        calls = []

        def flaky(*a):
            calls.append(1)
            if len(calls) < 3:
                raise Dead()

        m._discard_draft_records = flaky
        with patch.object(m.time, "sleep"):
            self.assertTrue(m._safe_discard_draft_records("R", "C"))
        self.assertEqual(len(calls), 3)
        self.assertEqual(f.db.rollback.call_count, 2)

    def test_safe_discard_never_raises(self):
        class Dead(Exception):
            pass
        f = _fake_frappe()
        f.QueryDeadlockError = Dead
        f.log_error = MagicMock()
        m = _load(f)
        m._discard_draft_records = MagicMock(side_effect=Dead())
        with patch.object(m.time, "sleep"):
            self.assertFalse(m._safe_discard_draft_records("R", "C"))
        f.log_error.assert_called()
        m._discard_draft_records = MagicMock(side_effect=RuntimeError("x"))
        self.assertFalse(m._safe_discard_draft_records("R", "C"))

    def test_purge_commits_after_each_successful_discard(self):
        f = _fake_frappe()
        f.get_all.side_effect = [[{"name": "R1", "conversation": "C1"}, {"name": "R2", "conversation": "C2"}], ["C3"]]
        m = _load(f)
        order = []
        f.db.commit.side_effect = lambda: order.append("commit")

        def discard(run, conv):
            order.append(f"discard:{run or conv}")
            return run != "R2"

        m._safe_discard_draft_records = discard
        utils = types.SimpleNamespace(add_to_date=lambda *a, **k: "cutoff")
        with patch.dict(sys.modules, {"frappe": types.SimpleNamespace(utils=utils), "frappe.utils": utils}):
            m.purge_draft_test_records()
        self.assertEqual(order, ["discard:R1", "commit", "discard:R2", "discard:C3", "commit"])

    def test_permission_message(self):
        f = _fake_frappe()
        doc = MagicMock()
        f.get_doc.return_value = doc
        doc.check_permission.side_effect = _PermErr("")
        with self.assertRaises(_PermErr) as cm:
            _load(f).run_agent_draft_test("a", "hi")
        self.assertTrue(str(cm.exception))

    def test_no_ip_rate_limit_decorator(self):
        src = open(os.path.join(ROOT, "ai", "agent", "agent_form_api.py")).read()
        self.assertNotIn("@rate_limit", src)


class HardeningF3F4F5(unittest.TestCase):
    def test_missing_agent_same_error_as_no_permission(self):
        f = _fake_frappe()
        f.get_doc.side_effect = _DneErr("Agent x not found")
        with self.assertRaises(_PermErr) as cm:
            _load(f).run_agent_draft_test("nope", "hi")
        self.assertIn("edit access", str(cm.exception))

    def test_bad_override_types_are_validation_errors(self):
        m = _load(_fake_frappe())
        for bad in (
            {"model": {"a": 1}},
            {"model": ["in", ["x"]]},
            {"provider": {"x": 1}},
            {"instructions": {"a": 1}},
            {"instructions": 5},
            {"temperature": True},
            {"instructions": "x" * (m.MAX_OVERRIDE_INSTRUCTIONS + 1)},
        ):
            with self.assertRaises(_ValErr, msg=str(bad)[:40]):
                m._clean_overrides(bad)

    def test_more_bad_values_rejected_with_key_name(self):
        m = _load(_fake_frappe())
        for bad, key in (
            ({"temperature": "hot"}, "temperature"),
            ({"temperature": 3}, "temperature"),
            ({"top_p": -0.1}, "top_p"),
            ({"top_p": float("nan")}, "top_p"),
            ({"agent_tool": "t1"}, "agent_tool"),
            ({"agent_knowledge": 5}, "agent_knowledge"),
        ):
            with self.assertRaises(_ValErr, msg=str(bad)) as cm:
                m._clean_overrides(bad)
            self.assertIn(key, str(cm.exception))

    def test_unknown_keys_ignored_and_reported(self):
        m = _load(_fake_frappe())
        raw = {"instructions": "x", "max_tokens": "lots", "disabled": 1}
        self.assertEqual(m._clean_overrides(raw), {"instructions": "x"})
        self.assertEqual(m._ignored_override_keys(raw), ["disabled", "max_tokens"])
        self.assertEqual(m._ignored_override_keys('{"zzz": 1, "model": "m"}'), ["zzz"])
        self.assertEqual(m._ignored_override_keys(None), [])
        self.assertEqual(m._ignored_override_keys({"model": "m"}), [])

    def test_row_values_validated(self):
        m = _load(_fake_frappe())
        ok = m._clean_table_rows(
            "agent_knowledge",
            [{"knowledge_source": "k", "max_chunks": "5", "min_score": 0.5, "enabled": True, "mode": "Optional",
              "search_mode": "Hybrid", "description": "d", "priority": 0, "token_budget": 2000}],
            "knowledge_source", m.DRAFT_TABLES["agent_knowledge"][2],
        )
        self.assertEqual(ok[0]["max_chunks"], 5)
        self.assertEqual(ok[0]["enabled"], 1)
        keys = m.DRAFT_TABLES["agent_knowledge"][2]
        for col, bad in (
            ("max_chunks", "lots"), ("max_chunks", 1e12), ("max_chunks", -1), ("max_chunks", 1.5),
            ("max_chunks", [1]), ("token_budget", {"a": 1}), ("priority", True), ("min_score", 1.5),
            ("min_score", float("nan")), ("min_score", "x"), ("enabled", 2), ("enabled", "yes"),
            ("auto_filter", [1]), ("mode", 5), ("mode", ["Optional"]), ("search_mode", {"a": 1}),
            ("description", "x" * 1001), ("mode", "x" * 141),
        ):
            with self.assertRaises(_ValErr, msg=f"{col}={bad!r}") as cm:
                m._clean_table_rows("agent_knowledge", [{"knowledge_source": "k", col: bad}], "knowledge_source", keys)
            self.assertIn(col, str(cm.exception))
            self.assertIn("agent_knowledge", str(cm.exception))

    def test_non_finite_numbers_rejected(self):
        m = _load(_fake_frappe())
        keys = m.DRAFT_TABLES["agent_knowledge"][2]
        for col in ("priority", "max_chunks", "token_budget", "min_score"):
            for bad in ("inf", "-inf", "1e400", "nan", 10**400, float("inf"), float("-inf"), float("nan")):
                with self.assertRaises(_ValErr, msg=f"{col}={bad!r}"):
                    m._clean_table_rows("agent_knowledge", [{"knowledge_source": "k", col: bad}],
                                        "knowledge_source", keys)

    def test_null_cells_dropped_not_rejected(self):
        m = _load(_fake_frappe())
        keys = m.DRAFT_TABLES["agent_knowledge"][2]
        row = {"knowledge_source": "k", **{c: None for c in keys}}
        self.assertEqual(m._clean_table_rows("agent_knowledge", [row], "knowledge_source", keys),
                         [{"knowledge_source": "k"}])

    def test_long_link_value_truncated_in_error(self):
        m = _load(_fake_frappe())
        keys = m.DRAFT_TABLES["agent_knowledge"][2]
        with self.assertRaises(_ValErr) as cm:
            m._clean_table_rows("agent_knowledge", [{"knowledge_source": "L" * 5000, "max_chunks": "x"}],
                                "knowledge_source", keys)
        self.assertLess(len(str(cm.exception)), 200)

    def test_list_lengths_capped(self):
        f = _fake_frappe()
        m = _load(f)
        with self.assertRaises(_ValErr):
            m._clean_overrides({"agent_tool": [f"t{i}" for i in range(101)]})
        with self.assertRaises(_ValErr):
            m._clean_overrides({"agent_skill": [f"s{i}" for i in range(101)]})
        m._clean_overrides({"agent_tool": [f"t{i}" for i in range(100)]})

    def test_blank_temperature_dropped(self):
        m = _load(_fake_frappe())
        self.assertEqual(m._clean_overrides({"temperature": "", "top_p": None, "instructions": "x"}),
                         {"instructions": "x"})
        self.assertEqual(m._clean_overrides({"temperature": "0.2"}), {"temperature": 0.2})

    def test_ignored_cap(self):
        m = _load(_fake_frappe())
        keys = sorted(f"k{i:03d}" + "x" * 100 for i in range(25))
        shown, more = m._cap_ignored(keys)
        self.assertEqual(len(shown), 20)
        self.assertEqual(more, 5)
        self.assertTrue(all(len(k) == 64 for k in shown))
        self.assertEqual(m._cap_ignored(["a"]), (["a"], 0))

    def _run_endpoint(self, f, execute, overrides):
        m = _load(f)
        f.logger = MagicMock()
        f.flags = MagicMock()
        f.flags.get.return_value = []
        f.has_permission.return_value = True
        da = types.SimpleNamespace(clean_grants=lambda g: [], set_grants=MagicMock(), clear_grants=MagicMock())
        huf_ai = types.ModuleType("huf.ai")
        huf_ai.draft_approvals = da
        integ = types.ModuleType("huf.ai.agent.integration")
        integ.ConversationManager = MagicMock()
        integ._execute_agent_run = execute
        integ._resolve_effective_model = lambda *a, **k: ("P", "M", "M")
        integ._next_run_sequence = lambda c: 1
        m._check_draft_spend_cap = lambda *a: None
        m._safe_discard_draft_records = lambda *a: None
        m._draft_tool_calls = lambda *a: []
        mods = {"huf.ai": huf_ai, "huf.ai.draft_approvals": da, "huf.ai.agent.integration": integ}
        with patch.dict(sys.modules, mods):
            return m.run_agent_draft_test("a", "hi", overrides)

    def test_unknown_keys_reported_on_success_and_error_paths(self):
        many = {f"junk{i:02d}": 1 for i in range(25)}
        many["max_tokens"] = "lots"
        f = _fake_frappe()
        out = self._run_endpoint(f, lambda **k: {"response": "ok"}, many)
        self.assertEqual(len(out["ignored_overrides"]), 20)
        self.assertEqual(out["ignored_overrides_more"], 6)
        f.logger.return_value.warning.assert_called_once()

        def boom(**k):
            raise RuntimeError("API key not valid")

        out = self._run_endpoint(_fake_frappe(), boom, {"max_tokens": "lots"})
        self.assertFalse(out["success"])
        self.assertEqual(out["error_code"], "missing_api_key")
        self.assertEqual(out["ignored_overrides"], ["max_tokens"])
        self.assertEqual(out["ignored_overrides_more"], 0)

    def test_rate_limit_hit_before_validation_and_log(self):
        f = _fake_frappe()
        f.cache.incrby.return_value = 11
        f.cache.ttl.return_value = 30
        f.logger = MagicMock()
        f.db.exists.return_value = False
        with self.assertRaises(_ValErr) as cm:
            self._run_endpoint(f, lambda **k: {}, {"agent_tool": ["nope"], "zzz": 1})
        self.assertIn("Too many", str(cm.exception))
        f.logger.assert_not_called()

    def test_good_overrides_pass(self):
        m = _load(_fake_frappe())
        out = m._clean_overrides({"instructions": "hi", "temperature": 0.5, "model": "m", "provider": None})
        self.assertEqual(out, {"instructions": "hi", "temperature": 0.5, "model": "m"})

    def test_public_endpoints_rate_limit_user_keyed(self):
        import ast

        for rel in (("ai", "chat_api.py"), ("ai", "agent", "integration.py")):
            tree = ast.parse(open(os.path.join(ROOT, *rel)).read())
            found = False
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    for d in node.decorator_list:
                        if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "compat_rate_limit":
                            kw = {k.arg: getattr(k.value, "value", None) for k in d.keywords}
                            if kw.get("key") == "agent_name":
                                found = True
                                self.assertIs(kw.get("user_based"), True, node.name)
                                self.assertIs(kw.get("ip_based"), True, node.name)
            self.assertTrue(found, rel)

    def test_redis_index_name_keeps_legacy_form(self):
        src = open(os.path.join(ROOT, "ai", "knowledge", "backends", "redis_backend.py")).read()
        line = [l for l in src.split("def _create_index")[1].splitlines() if "self.index_name =" in l][0]
        self.assertEqual(line.strip(), 'self.index_name = f"{self.index_prefix}_{frappe.scrub(self.knowledge_source)}"')

    def test_name_length_cap_uses_constant(self):
        m = _load(_fake_frappe())
        with self.assertRaises(_ValErr):
            m._clean_overrides({"model": "x" * (m.MAX_OVERRIDE_NAME_LENGTH + 1)})
        m._clean_overrides({"model": "x" * m.MAX_OVERRIDE_NAME_LENGTH})


if __name__ == "__main__":
    unittest.main()
