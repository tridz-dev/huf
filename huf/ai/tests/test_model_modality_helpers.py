"""T0: modality helpers, workspace default model and context-window lookup.

frappe is stubbed (no site, DB, network or LLM); modules are loaded by path.
"""

import importlib.util
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

PKG = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


class _Throw(Exception):
    pass


def _stub_frappe(**db):
    f = types.ModuleType("frappe")
    f._ = lambda s, *a, **k: s
    f.PermissionError = type("PermissionError", (Exception,), {})
    f.ValidationError = _Throw

    def throw(msg, exc=_Throw, *a, **k):
        raise exc(msg)

    f.throw = throw
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    f.db = MagicMock()
    f.get_all = MagicMock(return_value=[])
    f.has_permission = MagicMock(return_value=True)
    f.session = types.SimpleNamespace(user="u@x.com")
    f.get_roles = lambda u=None: ["System Manager"]
    f.model = types.ModuleType("frappe.model")
    f.model.document = types.ModuleType("frappe.model.document")
    f.model.document.Document = type("Document", (), {})
    return f


def _load(rel, name, f):
    perms = types.ModuleType("huf.permissions")
    perms.has_capability = MagicMock(return_value=True)
    rl = types.ModuleType("frappe.rate_limiter")
    rl.rate_limit = lambda **kw: (lambda fn: fn)
    mods = {"frappe": f, "frappe.model": f.model, "frappe.model.document": f.model.document,
            "huf.permissions": perms, "frappe.rate_limiter": rl}
    with patch.dict(sys.modules, mods):
        spec = importlib.util.spec_from_file_location(name, os.path.join(PKG, *rel))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    return m


def _ai_model(f):
    return _load(("huf", "doctype", "ai_model", "ai_model.py"), "ai_model_t0", f)


def _form(f, ai_model_mod):
    m = _load(("ai", "agent", "agent_form_api.py"), "form_t0", f)
    # _is_decision_only imports lazily; route it to the loaded module.
    m._is_decision_only = ai_model_mod.is_decision_only_model
    return m


class TestIsDecisionOnly(unittest.TestCase):
    def setUp(self):
        self.f = _stub_frappe()
        self.m = _ai_model(self.f)

    def _by_name(self, value):
        self.f.db.get_value.return_value = value
        return self.m.is_decision_only_model("some-model")

    def test_name_lookup_matrix(self):
        cases = {
            "Decision": True, " Decision ": True, "Decision,Decision": True,
            "Decision,": True, ",Decision": True,
            "Decision,Text": False, "Text,Decision": False, "Text": False,
            "decision": False,  # case-sensitive, matches the validator vocabulary
            "": False, None: False, ",": False,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertIs(self._by_name(raw), expected)

    def test_looks_up_ai_model_modalities(self):
        self.f.db.get_value.return_value = "Decision"
        self.m.is_decision_only_model("m1")
        self.f.db.get_value.assert_called_once_with("AI Model", "m1", "modalities")

    def test_doc_objects_never_hit_db(self):
        self.assertTrue(self.m.is_decision_only_model(types.SimpleNamespace(modalities="Decision")))
        self.assertFalse(self.m.is_decision_only_model(types.SimpleNamespace(modalities="Vision,OCR")))
        self.assertFalse(self.m.is_decision_only_model(types.SimpleNamespace()))
        self.assertFalse(self.m.is_decision_only_model(types.SimpleNamespace(modalities=None)))
        self.f.db.get_value.assert_not_called()


class TestRejectDecisionOnly(unittest.TestCase):
    def setUp(self):
        self.f = _stub_frappe()
        self.m = _ai_model(self.f)
        unavailable = types.ModuleType("huf.ai.providers.unavailable")

        class ProviderUnavailableError(Exception):
            def __init__(self, msg, log_message=None):
                super().__init__(msg)
                self.log_message = log_message

        unavailable.ProviderUnavailableError = ProviderUnavailableError
        self.err = ProviderUnavailableError
        p = patch.dict(sys.modules, {"huf.ai.providers.unavailable": unavailable})
        p.start()
        self.addCleanup(p.stop)

    def test_none_and_non_decision_pass(self):
        self.m.reject_decision_only_model(None, "m", "chat")
        self.m.reject_decision_only_model(types.SimpleNamespace(modalities="Text,Vision"), "m", "chat")

    def test_decision_only_raises_with_model_and_entry_point(self):
        with self.assertRaises(self.err) as cm:
            self.m.reject_decision_only_model(types.SimpleNamespace(modalities="Decision"), "dm", "stream")
        self.assertIn("dm", str(cm.exception))
        self.assertIn("stream", cm.exception.log_message)


class TestValidateModalities(unittest.TestCase):
    def setUp(self):
        self.f = _stub_frappe()
        self.m = _ai_model(self.f)

    def _doc(self, modalities):
        doc = self.m.AIModel.__new__(self.m.AIModel)
        doc.get = lambda k, d=None: {"modalities": modalities}.get(k, d)
        return doc

    def test_normalizes_whitespace_and_blanks(self):
        d = self._doc(" Text , Vision ,, OCR ")
        d._validate_modalities()
        self.assertEqual(d.modalities, "Text,Vision,OCR")

    def test_empty_leaves_untouched(self):
        d = self._doc("")
        d._validate_modalities()
        self.assertFalse(hasattr(d, "modalities") and d.modalities)

    def test_each_known_modality_accepted(self):
        for mod in self.m.MODEL_MODALITY_OPTIONS:
            with self.subTest(mod=mod):
                d = self._doc(mod)
                d._validate_modalities()
                self.assertEqual(d.modalities, mod)

    def test_invalid_rejected_and_listed(self):
        for bad in ("Audio", "text", "Text,Bogus"):
            with self.subTest(bad=bad):
                with self.assertRaises(_Throw) as cm:
                    self._doc(bad)._validate_modalities()
                self.assertIn(bad.split(",")[-1], str(cm.exception))


class TestIsChatModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = _stub_frappe()
        cls.fn = staticmethod(_form(f, _ai_model(f))._is_chat_model)

    def test_matrix(self):
        row = lambda n, mod="": {"model_name": n, "modalities": mod}  # noqa: E731
        cases = [
            (row("gpt-5", "Text"), True),
            (row("gpt-5", "Text,Vision"), True),
            (row("gpt-5", "Vision"), True),
            (row("gpt-5", ""), True),
            (row("gpt-5", None), True),
            (row("gpt-5", "OCR"), False),
            (row("gpt-5", "Transcription"), False),
            (row("gpt-5", "Embeddings"), False),
            (row("gpt-5", "Speech-to-Speech"), False),
            (row("gpt-5", "Decision"), False),
            (row("gpt-5", "TEXT"), True),  # picker lowercases modalities
            (row("text-embedding-3-small", "Text"), False),
            (row("whisper-1"), False),
            (row("tts-1"), False),
            (row("DALL-E-3"), False),
            (row("gpt-image-2", "Text"), False),
            ({"name": "gpt-5", "modalities": "Text"}, True),  # falls back to name
            ({"modalities": "Text"}, True),
        ]
        for r, expected in cases:
            with self.subTest(r=r):
                self.assertIs(self.fn(r), expected)


class TestWorkspaceDefaultModel(unittest.TestCase):
    def _env(self, saved, owner=None, rows=(), modalities=None):
        f = _stub_frappe()
        f.db.get_single_value.side_effect = lambda dt, fld: saved.get(fld)
        modalities = modalities or {}

        def get_value(dt, name, field):
            if field == "provider":
                return (owner or {}).get(name)
            return modalities.get(name)

        f.db.get_value.side_effect = get_value
        f.get_all.return_value = list(rows)
        return f, _form(f, _ai_model(f))

    def test_saved_default_wins(self):
        _, m = self._env({"default_provider": "P", "default_model": "a"}, {"a": "P"})
        self.assertEqual(m.get_workspace_default_model(), {"provider": "P", "model": "a"})

    def test_provider_mismatch_corrected_to_model_owner(self):
        _, m = self._env({"default_provider": "Old", "default_model": "a"}, {"a": "New"})
        self.assertEqual(m.get_workspace_default_model(), {"provider": "New", "model": "a"})

    def test_model_only_uses_owner(self):
        _, m = self._env({"default_model": "a"}, {"a": "P"})
        self.assertEqual(m.get_workspace_default_model(), {"provider": "P", "model": "a"})

    def test_decision_only_saved_default_skipped_for_first_chat_model(self):
        rows = [{"name": "dm", "model_name": "dm", "provider": "P", "modalities": "Decision"},
                {"name": "chat", "model_name": "chat", "provider": "P", "modalities": "Text"}]
        _, m = self._env({"default_provider": "P", "default_model": "dm"}, {"dm": "P"}, rows,
                         {"dm": "Decision"})
        self.assertEqual(m.get_workspace_default_model(), {"provider": "P", "model": "chat"})

    def test_deleted_saved_model_falls_back(self):
        rows = [{"name": "chat", "model_name": "chat", "provider": "P", "modalities": "Text"}]
        _, m = self._env({"default_provider": "P", "default_model": "gone"}, {}, rows)
        self.assertEqual(m.get_workspace_default_model(), {"provider": "P", "model": "chat"})

    def test_fallback_skips_non_chat_and_providerless(self):
        rows = [
            {"name": "e", "model_name": "e", "provider": "P", "modalities": "Embeddings"},
            {"name": "np", "model_name": "np", "provider": None, "modalities": "Text"},
            {"name": "ocr", "model_name": "ocr", "provider": "P", "modalities": "OCR"},
            {"name": "v", "model_name": "v", "provider": "Q", "modalities": "Text,Vision"},
        ]
        _, m = self._env({}, rows=rows)
        self.assertEqual(m.get_workspace_default_model(), {"provider": "Q", "model": "v"})

    def test_only_non_chat_models_gives_none_pair(self):
        rows = [{"name": "e", "model_name": "e", "provider": "P", "modalities": "Embeddings"}]
        _, m = self._env({}, rows=rows)
        self.assertEqual(m.get_workspace_default_model(), {"provider": None, "model": None})

    def test_guest_and_no_read_permission_denied(self):
        f, m = self._env({})
        f.session.user = "Guest"
        with self.assertRaises(f.PermissionError):
            m.get_workspace_default_model()
        f.session.user = "u@x.com"
        f.has_permission.return_value = False
        with self.assertRaises(f.PermissionError):
            m.get_workspace_default_model()


class TestSetWorkspaceDefaultModel(unittest.TestCase):
    def _env(self, owner, modalities, roles=("System Manager",)):
        f = _stub_frappe()
        f.get_roles = lambda u=None: list(roles)
        f.db.get_value.side_effect = lambda dt, n, fld: (owner if fld == "provider" else modalities)
        return f, _form(f, _ai_model(f))

    def test_saves_owner_provider(self):
        f, m = self._env("P", "Text")
        self.assertEqual(m.set_workspace_default_model(None, "a"), {"provider": "P", "model": "a"})
        f.db.set_single_value.assert_called_once_with(
            "Agent Settings", {"default_provider": "P", "default_model": "a"})

    def test_rejections_do_not_write(self):
        cases = [
            (dict(owner="P", modalities="Decision"), (None, "a"), _Throw),
            (dict(owner=None, modalities="Text"), (None, "a"), _Throw),
            (dict(owner="P", modalities="Text"), ("Other", "a"), _Throw),
            (dict(owner="P", modalities="Text"), ("P", ""), _Throw),
            (dict(owner="P", modalities="Text", roles=("Huf User",)), ("P", "a"), None),
        ]
        for kw, args, exc in cases:
            with self.subTest(kw=kw, args=args):
                f, m = self._env(**kw)
                with self.assertRaises(exc or f.PermissionError):
                    m.set_workspace_default_model(*args)
                f.db.set_single_value.assert_not_called()


class TestContextWindowLitellm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = _stub_frappe()
        norm = types.ModuleType("huf.ai.providers.litellm")
        norm._normalize_model_name = lambda name, prov, brand=None: f"openai/{name}"
        cls.mods = {"huf.ai.providers.litellm": norm}
        cls.f = f
        with patch.dict(sys.modules, {"frappe": f, **cls.mods}):
            spec = importlib.util.spec_from_file_location(
                "model_metadata_t0", os.path.join(PKG, "ai", "model_metadata.py"))
            cls.m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.m)

    def _lookup(self, cost, name="gpt-x"):
        fake = types.SimpleNamespace(model_cost=cost)
        with patch.dict(sys.modules, {"litellm": fake, **self.mods}):
            return self.m._context_window_from_litellm(name, "OpenAI", "openai")

    def test_exact_normalized_key(self):
        self.assertEqual(self._lookup({"openai/gpt-x": {"max_input_tokens": 1000}}), 1000)

    def test_raw_name_key(self):
        self.assertEqual(self._lookup({"gpt-x": {"max_input_tokens": 2000}}), 2000)

    def test_segment_fallback_tolerates_vendor_prefix(self):
        self.assertEqual(self._lookup({"azure/eu/gpt-x": {"max_input_tokens": 3000}}), 3000)

    def test_segment_fallback_does_not_match_substrings(self):
        self.assertIsNone(self._lookup({"xgpt-x": {"max_input_tokens": 1}, "gpt-xy": {"max_input_tokens": 1}}, "gpt-x"))

    def test_regex_metacharacters_in_name_are_escaped(self):
        self.assertIsNone(self._lookup({"gptXx": {"max_input_tokens": 5}}, "gpt.x"))

    def test_missing_zero_or_garbage_values(self):
        self.assertIsNone(self._lookup({}))
        self.assertIsNone(self._lookup({"openai/gpt-x": {"max_input_tokens": 0}}))
        self.assertIsNone(self._lookup({"openai/gpt-x": {}}))
        self.assertIsNone(self._lookup({"openai/gpt-x": {"max_input_tokens": "n/a"}}))

    def test_blank_name_and_missing_litellm_never_raise(self):
        self.assertIsNone(self.m._context_window_from_litellm("", "P", "b"))
        with patch.dict(sys.modules, {"litellm": None, **self.mods}):
            self.assertIsNone(self.m._context_window_from_litellm("gpt-x", "P", "b"))

    def test_explicit_record_value_beats_litellm(self):
        doc = MagicMock()
        doc.get.side_effect = lambda k: {"context_window": 4096, "model_name": "gpt-x"}.get(k)
        doc.context_window = 4096
        self.f.get_cached_doc = MagicMock(return_value=doc)
        with patch.object(self.m, "_context_window_from_litellm", side_effect=AssertionError):
            self.assertEqual(self.m.resolve_model_context_window("gpt-x"), 4096)

    def test_zero_record_value_falls_through_to_litellm(self):
        doc = MagicMock()
        doc.get.side_effect = lambda k: {"context_window": 0, "model_name": "gpt-x"}.get(k)
        self.f.get_cached_doc = MagicMock(return_value=doc)
        with patch.object(self.m, "_context_window_from_litellm", return_value=777) as ll:
            self.assertEqual(self.m.resolve_model_context_window("gpt-x", "OpenAI", "openai"), 777)
        ll.assert_called_once_with("gpt-x", "OpenAI", "openai")


if __name__ == "__main__":
    unittest.main()
