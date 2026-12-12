import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

QA = Path(__file__).resolve().parents[1] / "qa"


def load(name, stubs):
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(name, QA / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class ShellScriptTests(unittest.TestCase):
    def test_scripts_parse(self):
        for name in ("rts_qa_site.sh", "remote_qa_up.sh", "remote_qa_reset.sh"):
            r = subprocess.run(["bash", "-n", str(QA / name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")

    def test_remote_up_links_app_before_site_install_and_uses_static_wsgi(self):
        src = (QA / "remote_qa_up.sh").read_text()
        self.assertLess(src.index("link-app"), src.index("install-app huf"))
        # new-site must not be asked to install huf (the rts bench up --apps huf failure)
        new_site = [ln for ln in src.splitlines() if ln.strip().startswith('[ -d') and "new-site" in ln][0]
        self.assertNotIn("--apps", new_site)
        self.assertIn("static_wsgi:application", src)

    def test_remote_up_starts_bench_before_install_and_migrate(self):
        # a fresh bench has no redis until started; install-app/migrate need it
        src = (QA / "remote_qa_up.sh").read_text()
        start = src.index('"$FB" start "$BENCH"')
        self.assertLess(start, src.index("install-app huf"))
        self.assertLess(start, src.index('"$SITE" migrate'))

    def test_driver_never_prints_key_files(self):
        src = (QA / "rts_qa_site.sh").read_text()
        self.assertIn("secrets push", src)
        self.assertNotIn("--reveal", src)


class StaticWsgiTests(unittest.TestCase):
    def test_wraps_application_with_statics(self):
        calls = []
        fa = types.ModuleType("frappe.app")
        fa.application = "plain"

        def with_statics():
            calls.append(1)
            fa.application = "wrapped"

        fa.application_with_statics = with_statics
        pkg = types.ModuleType("frappe")
        pkg.app = fa
        mod = load("static_wsgi", {"frappe": pkg, "frappe.app": fa})
        self.assertEqual(calls, [1])
        self.assertEqual(mod.application, "wrapped")


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.frappe = types.ModuleType("frappe")
        self.frappe.local = types.SimpleNamespace(site="prod.example.com")
        self.frappe.conf = {}
        self.frappe.set_user = lambda u: None
        self.seed = load("seed_qa_agents", {"frappe": self.frappe})

    def test_reads_keys_first_value_wins_and_skips_blank(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "huf-ai.env").write_text("GEMINI_API_KEY=\nOPENAI_API_KEY='o1'\n# c\n")
            Path(d, "gemini.env").write_text("GEMINI_API_KEY=g1\nOPENAI_API_KEY=o2\n")
            old = os.environ.get("USE_LLM_SECRETS_DIR")
            os.environ["USE_LLM_SECRETS_DIR"] = d
            try:
                keys = self.seed._read_keys()
            finally:
                os.environ.pop("USE_LLM_SECRETS_DIR") if old is None else os.environ.update(USE_LLM_SECRETS_DIR=old)
        self.assertEqual(keys, {"GEMINI_API_KEY": "g1", "OPENAI_API_KEY": "o1"})

    def test_run_rejects_unknown_provider(self):
        with self.assertRaises(ValueError):
            self.seed.run("Nope")

    def test_reset_refuses_non_qa_site(self):
        with self.assertRaises(RuntimeError):
            self.seed.reset()
        self.frappe.local.site = "x.localhost"  # localhost but allow_tests off
        with self.assertRaises(RuntimeError):
            self.seed.reset()

    def test_provider_models_cover_three_vendors(self):
        self.assertEqual(set(self.seed.PROVIDERS), {"Google", "Anthropic", "OpenAI"})


if __name__ == "__main__":
    unittest.main()
