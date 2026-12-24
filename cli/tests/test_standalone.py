import ast
import subprocess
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


def test_output_appears_at_once_when_it_goes_to_a_pipe(tmp_path):
	"""The sign-in code has to be readable while the command is still waiting for approval."""
	code = "import sys; from huf_cli.main import main; main(['status']); print(sys.stdout.line_buffering)"
	env = {"HOME": str(tmp_path), "PATH": "/nonexistent"}
	done = subprocess.run([sys.executable, "-c", code], env=env, cwd=Path(huf_cli.__file__).parent.parent, capture_output=True, text=True)
	assert done.stdout.splitlines()[-1] == "True", done.stderr
