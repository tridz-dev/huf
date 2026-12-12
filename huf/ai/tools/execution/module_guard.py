"""Sandbox guard: public attributes must not hand out modules the profile did not allow.

An allowed module exposes the modules it imported itself (``re.enum.sys.modules['os']``).
Attribute results and ``from x import y`` results that are modules are therefore checked
against the same ``allowed_modules`` policy as ``import``.
"""

from __future__ import annotations

from types import ModuleType


def module_allowed(module: ModuleType, allowed_modules) -> bool:
	allowed = set(allowed_modules or [])
	name = getattr(module, "__name__", "") or ""
	return "*" in allowed or name in allowed or name.split(".")[0] in allowed


def check_attr_result(value, allowed_modules):
	"""Return ``value``; raise AttributeError when it is a module outside the allowlist."""
	if isinstance(value, ModuleType) and not module_allowed(value, allowed_modules):
		raise AttributeError(f"access to module {value.__name__!r} is not permitted by execution profile policy")
	return value


def check_fromlist(module, fromlist, allowed_modules):
	"""Return ``module``; raise ImportError when ``from module import x`` would bind a disallowed module."""
	for item in fromlist or ():
		if not isinstance(item, str) or item == "*":
			continue
		try:
			value = getattr(module, item, None)
		except Exception:
			continue
		if isinstance(value, ModuleType) and not module_allowed(value, allowed_modules):
			raise ImportError(f"Import of module '{value.__name__}' is not permitted by execution profile policy")
	return module
