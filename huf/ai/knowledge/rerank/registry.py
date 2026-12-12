"""Reranker registry: built-ins plus the ``huf_knowledge_rerankers`` hook.

Same shadowing rules as ``huf_knowledge_backends``: a hook cannot override a built-in
key, and the first registration of a duplicate key wins.
"""

from __future__ import annotations

import frappe
from frappe import _

from .base import Reranker

_BUILTIN_RERANKERS = {
	"litellm": "huf.ai.knowledge.rerank.litellm_reranker.LiteLLMReranker",
	"bge_local": "huf.ai.knowledge.rerank.bge_local.BGELocalReranker",
	"decision": "huf.ai.knowledge.rerank.decision_reranker.DecisionReranker",
}


def _iter_hook_rerankers(app: str):
	app_hooks = frappe.get_hooks("huf_knowledge_rerankers", app_name=app) or {}
	if isinstance(app_hooks, dict):
		entries = list(app_hooks.items())
	elif isinstance(app_hooks, list):
		entries = []
		for entry in app_hooks:
			if isinstance(entry, dict):
				entries.extend(entry.items())
			else:
				frappe.logger().warning(
					_("huf_knowledge_rerankers entry in app '{0}' must be a dict; got {1}").format(
						app, type(entry).__name__
					)
				)
	else:
		return
	for key, dotted_paths in entries:
		if isinstance(dotted_paths, str):
			dotted_paths = [dotted_paths]
		if dotted_paths:
			yield key, dotted_paths[0]


def get_reranker_registry() -> dict[str, str]:
	registry = dict(_BUILTIN_RERANKERS)
	for app in frappe.get_installed_apps():
		for key, dotted in _iter_hook_rerankers(app):
			if key in _BUILTIN_RERANKERS:
				frappe.logger().warning(
					_("huf_knowledge_rerankers in app '{0}' tried to override built-in reranker '{1}'; skipping.").format(
						app, key
					)
				)
				continue
			if key in registry:
				frappe.logger().warning(
					_("huf_knowledge_rerankers in app '{0}' declares duplicate reranker '{1}'; keeping first.").format(
						app, key
					)
				)
				continue
			registry[key] = dotted
	return registry


def get_reranker(key: str) -> Reranker:
	registry = get_reranker_registry()
	if key not in registry:
		frappe.throw(_("Unknown reranker: {0}").format(key))
	cls = frappe.get_attr(registry[key])
	if not isinstance(cls, type) or not issubclass(cls, Reranker):
		frappe.throw(_("Reranker '{0}' ({1}) must be a subclass of Reranker.").format(key, registry[key]))
	return cls()
