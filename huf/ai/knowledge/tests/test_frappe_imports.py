"""Every use of frappe must be covered by an import, or the call fails at runtime with a NameError.

A swallowed NameError once stopped the knowledge search tool from being offered to agents."""

import ast
import unittest
from pathlib import Path

ROOTS = (
	Path(__file__).resolve().parents[1],  # huf/ai/knowledge
	Path(__file__).resolve().parents[3] / "huf" / "doctype" / "integration_credential",
)


def _imports_frappe(nodes) -> bool:
	for node in nodes:
		if isinstance(node, ast.Import) and any((a.asname or a.name.split(".")[0]) == "frappe" for a in node.names):
			return True
		if isinstance(node, ast.ImportFrom) and any((a.asname or a.name) == "frappe" for a in node.names):
			return True
	return False


def uncovered_uses(tree: ast.Module) -> list[int]:
	"""Line numbers where frappe is used with no module-level import and no import in an enclosing function."""
	bad = []

	def visit(node, covered):
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
			covered = covered or _imports_frappe(ast.walk(node))
		if isinstance(node, ast.Name) and node.id == "frappe" and not covered:
			bad.append(node.lineno)
		for child in ast.iter_child_nodes(node):
			visit(child, covered)

	visit(tree, False)
	return bad


def _module_level(tree: ast.Module) -> bool:
	return _imports_frappe(n for n in tree.body)


class TestFrappeImports(unittest.TestCase):
	def test_every_use_of_frappe_is_imported(self):
		missing = []
		for root in ROOTS:
			for path in sorted(root.rglob("*.py")):
				if "tests" in path.parts:  # test modules stub frappe on purpose
					continue
				tree = ast.parse(path.read_text(encoding="utf-8"))
				if _module_level(tree):
					continue
				for line in uncovered_uses(tree):
					missing.append(f"{path}:{line}")
		self.assertEqual(missing, [], "frappe is used without an import")
