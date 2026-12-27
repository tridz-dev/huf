"""Extra v1 routes registered by installed apps and feature modules: the ``huf_api_v1_routes`` hook.

In ``hooks.py``::

    huf_api_v1_routes = ["my_app.api_routes"]

The dotted path names a module or object with ``api_v1_routes() -> Iterable[Route]`` (``huf.api.v1.registry.Route``).
Rules, enforced here so one app cannot weaken the API:

* every extension route needs authentication and a ``scope`` from ``scopes.ALLOWED_SCOPES``; core checks that scope
  before the handler runs (the handler still does its own permission checks);
* a route whose method and path, or whose ``operation_id``, is already taken is skipped and logged: core routes
  always win, and between apps the first registered wins.

A provider that fails to load is logged and skipped so one broken app does not take the API down. Routes are cached
per site and hook value. Outside a site (bench-less tests, the OpenAPI snapshot) Huf's own ``hooks.py`` is read.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import frappe

HOOK = "huf_api_v1_routes"

_cache: dict[tuple[str, tuple[str, ...]], tuple[Any, ...]] = {}


def _hook_paths() -> tuple[str, ...]:
	if getattr(frappe.local, "site", None):
		paths = frappe.get_hooks(HOOK) or []
	else:
		from huf import hooks

		paths = getattr(hooks, HOOK, None) or []
	paths = [paths] if isinstance(paths, str) else paths
	return tuple(dict.fromkeys(paths))


def _log(message: str) -> None:
	try:
		frappe.logger("huf").warning(message)
	except Exception:  # noqa: BLE001, S110 - no site or logger: the skip itself is the safe outcome
		pass


def _shape(route: Any) -> tuple:
	"""Method and path with every parameter written alike, so ``/a/{x}`` and ``/a/{y}`` count as one path."""
	from huf.api.v1.registry import _PARAM_RE

	return (route.method.upper(), tuple("{}" if _PARAM_RE.fullmatch(s) else s for s in route.segments))


def _scoped(route: Any) -> Any:
	from huf.api.v1.scopes import require_scope

	def call(context, **params):
		require_scope(context, route.scope)
		return route.resolve_handler()(context, **params)

	call.__name__ = f"ext_{route.operation_id}"
	return dataclasses.replace(route, handler=call)


def _accept(route: Any, taken_paths: set, taken_ids: set, allowed: frozenset, source: str) -> bool:
	from huf.api.v1.registry import Route

	if not isinstance(route, Route):
		_log(f"{HOOK}: {source} returned a non-Route entry; skipped")
		return False
	problem = None
	if not route.requires_auth or route.scope_exempt:
		problem = "must require authentication and a scope"
	elif not route.scope or route.scope not in allowed:
		problem = f"has unknown scope {route.scope!r}"
	elif _shape(route) in taken_paths:
		problem = "takes a method and path already registered"
	elif route.operation_id in taken_ids:
		problem = "reuses an operation id"
	if problem:
		_log(f"{HOOK}: route {route.method} {route.path} from {source} {problem}; skipped")
		return False
	return True


def _load(paths: tuple[str, ...], core_routes: tuple) -> tuple[Any, ...]:
	from huf.ai.channels.templates.lookup import resolve_plugin
	from huf.api.v1.scopes import ALLOWED_SCOPES

	taken_paths = {_shape(r) for r in core_routes}
	taken_ids = {r.operation_id for r in core_routes}
	out = []
	for path in paths:
		try:
			routes = list(resolve_plugin(path).api_v1_routes())
		except Exception as exc:  # noqa: BLE001 - one broken app must not take the API down
			_log(f"{HOOK}: {path} could not be loaded ({type(exc).__name__}); skipped")
			continue
		for route in routes:
			if _accept(route, taken_paths, taken_ids, ALLOWED_SCOPES, path):
				taken_paths.add(_shape(route))
				taken_ids.add(route.operation_id)
				out.append(_scoped(route))
	return tuple(out)


def extension_routes(core_routes: tuple) -> tuple[Any, ...]:
	"""Validated extension routes, in hook order (cached per site and hook value)."""
	paths = _hook_paths()
	if not paths:
		return ()
	key = (str(getattr(frappe.local, "site", "") or ""), paths)
	if key not in _cache:
		_cache[key] = _load(paths, core_routes)
	return _cache[key]


def clear_cache() -> None:
	_cache.clear()
