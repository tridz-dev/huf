import ast
import sys
from pathlib import Path

import huf_cli
import pytest

SOURCES = sorted(Path(huf_cli.__file__).parent.glob("*.py"))


@pytest.mark.skipif(not hasattr(sys, "stdlib_module_names"), reason="needs Python 3.10")
@pytest.mark.parametrize("source", SOURCES, ids=lambda p: p.name)
def test_only_the_standard_library_is_imported(source):
	allowed = set(sys.stdlib_module_names) | {"huf_cli"}
	for node in ast.walk(ast.parse(source.read_text())):
		names = []
		if isinstance(node, ast.Import):
			names = [alias.name for alias in node.names]
		elif isinstance(node, ast.ImportFrom):
			names = [node.module]
		for name in names:
			top = name.split(".")[0]
			assert top not in ("frappe", "huf")
			assert top in allowed, f"{source.name} imports {name}"
