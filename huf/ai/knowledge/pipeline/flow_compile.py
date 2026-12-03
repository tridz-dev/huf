"""One-way compile of a linear Flow graph into ``Knowledge Pipeline Stage`` rows.

The Flow canvas is only an editor: the stage list on the Knowledge Source stays the runtime truth, so the
indexer never imports Flow. This module is pure (graph dict in, row dicts out) and imports nothing from
``huf.ai.flow``; the node ids are plain strings shared by convention.

v1 accepts one trigger followed by a single chain of stage nodes. Branches, loops, orphans and non-stage
nodes are rejected with a message an admin can act on.
"""

from __future__ import annotations

import json

from .base import ERROR_POLICIES, validate_config
from .registry import get_stage_class

TRIGGER_TYPE = "knowledge.trigger.input_added"
STAGE_PREFIX = "knowledge.stage."
#: Per-node settings that belong to the stage row, not to the stage's own config.
ROW_KEYS = ("enabled", "on_error")


class FlowCompileError(ValueError):
	"""The Flow cannot be turned into a pipeline; the message says what to change."""


def _chain(graph: dict) -> list[dict]:
	nodes = [n for n in (graph or {}).get("nodes") or [] if isinstance(n, dict)]
	by_id = {n.get("id"): n for n in nodes}
	triggers = [n for n in nodes if n.get("type") == TRIGGER_TYPE]
	if len(triggers) != 1:
		raise FlowCompileError("Start the flow with exactly one 'Knowledge Input Added' trigger.")
	chain, seen, node = [], set(), triggers[0]
	while node is not None:
		if node["id"] in seen:
			raise FlowCompileError("The flow loops back on itself. An ingestion pipeline must be a straight line.")
		seen.add(node["id"])
		chain.append(node)
		nxt = node.get("next")
		if nxt in (None, ""):
			break
		if not isinstance(nxt, str):
			raise FlowCompileError(
				f"Step '{node['id']}' branches. Ingestion pipelines are a straight line: give each step one next step."
			)
		if nxt not in by_id:
			raise FlowCompileError(f"Step '{node['id']}' points to '{nxt}', which is not in the flow.")
		node = by_id[nxt]
	stray = sorted(str(n.get("id")) for n in nodes if n.get("id") not in seen)
	if stray:
		raise FlowCompileError(
			f"These steps are not on the pipeline path: {', '.join(stray)}. Connect or delete them (branches are not supported)."
		)
	return chain[1:]


def compile_flow_to_stage_rows(graph: dict) -> list[dict]:
	"""Return ordered row dicts ``{stage, phase, enabled, on_error, config}`` (config as JSON text).

	Raises ``FlowCompileError`` for any non-linear shape, non-stage node, unknown stage or invalid config.
	"""
	rows = []
	for node in _chain(graph):
		node_type = str(node.get("type") or "")
		if not node_type.startswith(STAGE_PREFIX):
			raise FlowCompileError(
				f"Step '{node.get('id')}' ({node_type}) is not an ingestion stage. Use only knowledge stage steps here."
			)
		name = node_type[len(STAGE_PREFIX) :]
		cls = get_stage_class(name)
		if cls is None:
			raise FlowCompileError(f"The stage '{name}' is not available on this site.")
		config = dict(node.get("config") or {})
		on_error = config.pop("on_error", "fail")
		enabled = config.pop("enabled", True)
		if on_error not in ERROR_POLICIES:
			raise FlowCompileError(f"Step '{node.get('id')}': on error must be one of {', '.join(ERROR_POLICIES)}.")
		try:
			config = validate_config(cls.config_schema, config)
		except ValueError as exc:
			raise FlowCompileError(f"Step '{node.get('id')}' ({name}): {exc}.") from exc
		rows.append(
			{
				"stage": name,
				"phase": cls.phase,
				"enabled": 1 if enabled else 0,
				"on_error": on_error,
				"config": json.dumps(config, sort_keys=True),
			}
		)
	return rows
