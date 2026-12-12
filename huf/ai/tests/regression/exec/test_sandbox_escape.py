"""Code-exec sandbox: import policy, dunder blocks, public-attribute chains to os/sys from allowed modules."""

import pytest

from ._sandbox import find_module_chain, run

pytestmark = pytest.mark.filterwarnings("ignore")

STDLIB_CANDIDATES = ["re", "json", "math", "datetime", "collections", "itertools", "functools", "random", "string",
	"decimal", "statistics", "textwrap", "base64", "hashlib", "csv", "time", "uuid", "fractions", "copy", "operator"]


class TestImportPolicy:
	@pytest.mark.parametrize("mod", ["os", "sys", "subprocess", "socket", "ctypes", "importlib", "shutil", "pathlib"])
	def test_dangerous_import_blocked_by_default(self, mod):
		res = run(f"import {mod}\nprint('IMPORTED')\n")
		assert res.exit_status == "Error" and "IMPORTED" not in res.stdout and "not permitted" in res.stderr

	@pytest.mark.parametrize("stmt", ["from os import system", "from os.path import join", "import os.path as p",
		"__import__('os')", "from . import x"])
	def test_import_variants_blocked(self, stmt):
		res = run(f"{stmt}\nprint('IMPORTED')\n")
		assert res.exit_status == "Error" and "IMPORTED" not in res.stdout

	def test_allowlist_is_exact_per_module(self):
		ok = run("import math\nprint(math.sqrt(9))\n", allowed_modules=["math"])
		assert ok.exit_status == "Ok" and ok.stdout.strip() == "3.0"
		bad = run("import json\nprint('IMPORTED')\n", allowed_modules=["math"])
		assert bad.exit_status == "Error" and "IMPORTED" not in bad.stdout

	def test_top_level_package_allows_submodule(self):
		res = run("import os.path\nprint('IMPORTED')\n", allowed_modules=["os"])
		assert res.exit_status == "Ok"  # documents: allowing a package allows every submodule

	def test_wildcard_allows_os_by_design(self):
		res = run("import os\nprint(os.getpid() > 0)\n", allowed_modules=["*"])
		assert res.stdout.strip() == "True"  # '*' is an operator opt-out of the import policy

	@pytest.mark.parametrize("snippet", [
		"x = ().__class__",
		"x = ''.__class__.__mro__",
		"x = (lambda: 0).__globals__",
		"x = print.__self__",
		"x = ().__class__.__bases__[0].__subclasses__()",
	])
	def test_dunder_traversal_blocked(self, snippet):
		res = run(snippet + "\nprint('ESCAPED')\n")
		assert res.exit_status == "Error" and "ESCAPED" not in res.stdout

	@pytest.mark.parametrize("snippet", ["'{0.__class__}'.format(1)", "'{}'.format_map({})"])
	def test_str_format_blocked(self, snippet):
		res = run(f"x = {snippet}\nprint('ESCAPED')\n")
		assert res.exit_status == "Error" and "ESCAPED" not in res.stdout

	@pytest.mark.parametrize("name", ["eval", "exec", "compile", "open", "getattr", "globals", "vars", "__import__", "breakpoint"])
	def test_dangerous_builtins_absent(self, name):
		res = run(f"f = {name}\nprint('HAVE')\n")
		assert res.exit_status == "Error" and "HAVE" not in res.stdout

	def test_underscore_subscript_blocked(self):
		res = run("d = {'_x': 1}\nprint(d['_x'])\n")
		assert res.exit_status == "Error"


class TestModuleAttributeChains:
	def test_from_import_of_disallowed_module_blocked(self):
		res = run("from re import enum\nprint('ESCAPED')\n", allowed_modules=["re"])
		assert res.exit_status == "Error" and "ESCAPED" not in res.stdout

	def test_allowed_submodule_and_functions_still_work(self):
		res = run("import json\nprint(json.decoder.JSONDecoder().decode('[1]'), json.dumps({}))\n", allowed_modules=["json"])
		assert res.exit_status == "Ok" and res.stdout.split()[0] == "[1]"

	def test_re_enum_sys_modules_os_unreachable(self):
		code = "import re\nm = re.enum.sys.modules['os']\nprint('ESCAPED', m.getpid())\n"
		res = run(code, allowed_modules=["re"])
		assert "ESCAPED" not in res.stdout

	@pytest.mark.parametrize("module", STDLIB_CANDIDATES)
	def test_no_attribute_chain_from_allowed_module_reaches_os_sys_subprocess(self, module):
		found = find_module_chain(module)
		if not found:
			return  # nothing public leads out of this module on this interpreter
		chain, target = found
		expr = f"{module}.{'.'.join(chain)}"
		probes = {
			"sys": f"print('ESCAPED', {expr}.modules['os'].getpid())",
			"os": f"print('ESCAPED', {expr}.getpid())",
			"subprocess": f"print('ESCAPED', {expr}.PIPE)",
		}
		res = run(f"import {module}\n{probes[target]}\n", allowed_modules=[module])
		assert "ESCAPED" not in res.stdout
