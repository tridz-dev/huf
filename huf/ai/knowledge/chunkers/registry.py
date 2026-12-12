"""Chunker registry: built-ins plus the ``huf_knowledge_chunkers`` hook.

Same shadowing rules as ``huf_knowledge_rerankers``: a hook cannot override a built-in
key, and the first registration of a duplicate key wins.
"""

from __future__ import annotations

import frappe
from frappe import _

from .base import Chunker

HOOK_NAME = "huf_knowledge_chunkers"

_BUILTIN_CHUNKERS = {
	"sentence": "huf.ai.knowledge.chunkers.builtin.SentenceChunker",
	"hierarchical": "huf.ai.knowledge.chunkers.builtin.HierarchicalChunker",
}

# Knowledge Source.chunking_strategy value -> registry key.
STRATEGY_KEYS = {
	"Sentence": "sentence",
	"Parent-Child": "hierarchical",
}
DEFAULT_CHUNKER = "sentence"


def _iter_hook_chunkers(app: str):
	app_hooks = frappe.get_hooks(HOOK_NAME, app_name=app) or {}
	if isinstance(app_hooks, dict):
		entries = list(app_hooks.items())
	elif isinstance(app_hooks, list):
		entries = []
		for entry in app_hooks:
			if isinstance(entry, dict):
				entries.extend(entry.items())
			else:
				frappe.logger().warning(
					_("{0} entry in app '{1}' must be a dict; got {2}").format(
						HOOK_NAME, app, type(entry).__name__
					)
				)
	else:
		return
	for key, dotted_paths in entries:
		if isinstance(dotted_paths, str):
			dotted_paths = [dotted_paths]
		if dotted_paths:
			yield key, dotted_paths[0]


def get_chunker_registry() -> dict[str, str]:
	registry = dict(_BUILTIN_CHUNKERS)
	for app in frappe.get_installed_apps():
		for key, dotted in _iter_hook_chunkers(app):
			if key in _BUILTIN_CHUNKERS:
				frappe.logger().warning(
					_("{0} in app '{1}' tried to override built-in chunker '{2}'; skipping.").format(
						HOOK_NAME, app, key
					)
				)
				continue
			if key in registry:
				frappe.logger().warning(
					_("{0} in app '{1}' declares duplicate chunker '{2}'; keeping first.").format(
						HOOK_NAME, app, key
					)
				)
				continue
			registry[key] = dotted
	return registry


def get_chunker(key: str) -> Chunker:
	registry = get_chunker_registry()
	if key not in registry:
		frappe.throw(_("Unknown chunker: {0}").format(key))
	cls = frappe.get_attr(registry[key])
	if not isinstance(cls, type) or not issubclass(cls, Chunker):
		frappe.throw(_("Chunker '{0}' ({1}) must be a subclass of Chunker.").format(key, registry[key]))
	return cls()


def chunker_key_for_source(source) -> str:
	"""Resolve the registry key for a Knowledge Source's chunking strategy.

	Known strategies map via ``STRATEGY_KEYS``; any other value that is itself a
	registered chunker key is used as-is; everything else falls back to sentence.
	"""
	strategy = getattr(source, "chunking_strategy", None)
	if strategy in STRATEGY_KEYS:
		return STRATEGY_KEYS[strategy]
	if strategy and strategy in get_chunker_registry():
		return strategy
	return DEFAULT_CHUNKER
