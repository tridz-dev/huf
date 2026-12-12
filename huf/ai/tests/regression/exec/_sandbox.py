"""Helpers for driving the real code-execution sandbox subprocess in regression tests."""

import importlib
import os
import types

import pytest

pytest.importorskip("RestrictedPython", reason="RestrictedPython is required for the end-to-end sandbox tests")

from huf.ai.tools import execution_sandbox as sandbox

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 5))
if os.path.isfile(os.path.join(_ROOT, "huf", "ai", "tools", "execution_sandbox.py")):
	_existing = os.environ.get("PYTHONPATH") or ""
	if _ROOT not in _existing.split(os.pathsep):
		os.environ["PYTHONPATH"] = _ROOT + os.pathsep + _existing


def limits(**over):
	base = {"max_wall_time_s": 20, "max_cpu_seconds": 60, "max_memory_mb": 0, "max_output_bytes": 65536}
	base.update(over)
	return base


def run(code, scratch_dir=None, allowed_modules=None, **limit_over):
	"""Run ``code`` in the real sandbox; returns the ExecutionResult."""
	return sandbox.run_sandboxed(code, limits(**limit_over), scratch_dir, allowed_modules=allowed_modules)


def find_module_chain(root_name, targets=("os", "sys", "subprocess"), max_depth=4):
	"""Shortest public-attribute chain from module ``root_name`` to a module in ``targets``.

	Returns ``(chain, target)`` where chain is a list of attribute names, or ``None``.
	"""
	root = importlib.import_module(root_name)
	seen = {id(root)}
	queue = [(root, [])]
	while queue:
		mod, path = queue.pop(0)
		if len(path) >= max_depth:
			continue
		for attr in sorted(vars(mod)):
			if attr.startswith("_"):
				continue
			val = vars(mod)[attr]
			if not isinstance(val, types.ModuleType) or id(val) in seen:
				continue
			seen.add(id(val))
			if val.__name__ in targets:
				return [*path, attr], val.__name__
			queue.append((val, [*path, attr]))
	return None
