"""T0 static lint: tests must not leave site config or settings changed behind.

Flags, in huf/**/test_*.py, a direct write to ``frappe.conf`` (item assign, ``del``, update/pop/
setdefault/clear) or a ``frappe.db.set_single_value`` that is not covered in the same class
(or function, for module-level tests) by a restore mechanism: ``patch.dict``/``patch.object``,
``addCleanup``/``addClassCleanup``, ``tearDown``/``tearDownClass``, or a ``try/finally``.

Audited exceptions go in ALLOWLIST as "relative/path.py::Scope" with a reason.
"""

import ast
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # .../huf (the python package dir)
ALLOWLIST: dict[str, str] = {
	# IntegrationTestCase classes: the single-value write sits in the test transaction, which the
	# framework rolls back after the class; nothing is committed.
	"ai/channels/tests/test_embedded_signup.py::TestConfig": "DB test, rolled back",
	"ai/evals/tests/test_dataset_io_bench.py::_set_flag": "DB test helper, rolled back",
	"ai/graph/tests/test_flow_branches_bench.py::_set_flag": "DB test helper (bench run-tests), rolled back",
	# `docker.frappe` is a per-test FakeFrappe swapped in by the fixture, not the site's frappe.conf.
	"ai/tests/regression/exec/test_docker_argv.py::TestDestructiveAndValidation": "writes a fake conf, not site config",
}

MUTATING_METHODS = {"update", "pop", "setdefault", "clear", "popitem"}
RESTORE_CALLS = {"addCleanup", "addClassCleanup", "enterContext", "enterClassContext", "doCleanups"}
RESTORE_DEFS = {"tearDown", "tearDownClass", "tearDown_class", "after_tests"}


def _dotted(node):
	parts = []
	while isinstance(node, ast.Attribute):
		parts.append(node.attr)
		node = node.value
	if isinstance(node, ast.Name):
		parts.append(node.id)
	return ".".join(reversed(parts))


def is_conf_write(node) -> bool:
	targets = []
	if isinstance(node, (ast.Assign, ast.AugAssign, ast.Delete)):
		targets = node.targets if hasattr(node, "targets") else [node.target]
	for t in targets:
		base = t.value if isinstance(t, ast.Subscript) else t
		if _dotted(base).endswith("frappe.conf") or (isinstance(t, ast.Attribute) and _dotted(t.value) == "frappe.conf"):
			return True
	if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
		owner = _dotted(node.func.value)
		if owner == "frappe.conf" and node.func.attr in MUTATING_METHODS:
			return True
		if _dotted(node.func) == "frappe.db.set_single_value":
			return True
	return False


def has_restore(scope) -> bool:
	for n in ast.walk(scope):
		if isinstance(n, ast.Call):
			name = _dotted(n.func)
			tail = name.rsplit(".", 1)[-1]
			if tail in RESTORE_CALLS or "isolate" in tail or "restore" in tail or name in ("patch.dict", "mock.patch.dict", "patch.object", "patch"):
				return True
		if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in RESTORE_DEFS:
			return True
		if isinstance(n, ast.Try) and n.finalbody:
			return True
	return False


def scopes(tree):
	"""(name, node) per top-level class and per top-level function."""
	for node in tree.body:
		if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
			yield node.name, node


def find_violations(source: str, relpath: str = "x.py") -> list[str]:
	out = []
	tree = ast.parse(source)
	for name, scope in scopes(tree):
		writes = [n for n in ast.walk(scope) if is_conf_write(n)]
		if writes and not has_restore(scope):
			key = f"{relpath}::{name}"
			if key not in ALLOWLIST:
				out.append(f"{key} (line {writes[0].lineno})")
	return out


def _test_files():
	skip = {"node_modules", "frontend", "public", "__pycache__", "dist"}
	for base, dirs, files in os.walk(ROOT):
		dirs[:] = sorted(d for d in dirs if d not in skip and not d.startswith("."))
		for name in sorted(files):
			if name.startswith("test_") and name.endswith(".py"):
				yield Path(base) / name


class TestLintLogic(unittest.TestCase):
	def test_unrestored_write_flagged(self):
		src = "class T:\n def test(self):\n  frappe.conf['k'] = 1\n"
		self.assertEqual(len(find_violations(src)), 1)

	def test_set_single_value_flagged(self):
		src = "def test_a():\n frappe.db.set_single_value('S','f',1)\n"
		self.assertEqual(len(find_violations(src)), 1)

	def test_patch_dict_ok(self):
		src = "class T:\n def setUp(self):\n  p = patch.dict(frappe.conf, {'k': 1})\n  p.start()\n  self.addCleanup(p.stop)\n"
		self.assertEqual(find_violations(src), [])

	def test_teardown_and_try_finally_ok(self):
		a = "class T:\n def test(self):\n  frappe.conf.update({'a': 1})\n def tearDown(self):\n  pass\n"
		b = "def test_f():\n try:\n  frappe.conf['k']=1\n finally:\n  frappe.conf.pop('k')\n"
		self.assertEqual(find_violations(a), [])
		self.assertEqual(find_violations(b), [])

	def test_reads_not_flagged(self):
		src = "class T:\n def test(self):\n  x = frappe.conf.get('k')\n  y = frappe.conf['k']\n"
		self.assertEqual(find_violations(src), [])

	def test_del_and_pop_flagged(self):
		self.assertEqual(len(find_violations("def t():\n del frappe.conf['k']\n")), 1)
		self.assertEqual(len(find_violations("def t():\n frappe.conf.pop('k')\n")), 1)


class TestRepoTests(unittest.TestCase):
	def test_no_unrestored_conf_mutation_in_repo_tests(self):
		violations = []
		for path in _test_files():
			try:
				source = path.read_text(encoding="utf-8")
				violations += find_violations(source, str(path.relative_to(ROOT)))
			except (SyntaxError, UnicodeDecodeError):
				continue
		self.assertEqual(violations, [], "tests mutate site config without restoring it")


if __name__ == "__main__":
	unittest.main()
