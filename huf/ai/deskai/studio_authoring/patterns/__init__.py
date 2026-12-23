"""Generic layout patterns: a page may give {"pattern": {"name", "slots"}} instead of "layout".

Expansion happens in validate_typed_plan before block validation, so the normalized plan, its hash and the
approval card contain the real expanded blocks and the pattern itself is not stored. Patterns are domain-free:
slots name data sources, fields and actions of the plan, and expansion output goes through the normal block validators.
To add one: patterns/<name>.py with NAME and expand(slots, ctx), plus one entry in REGISTRY.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.patterns import board, browse_detail, entry, overview, record, schedule, work_queue

REGISTRY = {m.NAME: m for m in (work_queue, browse_detail, overview, board, schedule, entry, record)}


def expand_pattern(value: Any, ctx) -> list[dict[str, Any]]:
	"""Return the raw layout blocks for a page's `pattern` value."""
	if not isinstance(value, Mapping) or set(value) != {"name", "slots"}:
		raise ContractError("A page pattern needs exactly name and slots")
	module = REGISTRY.get(value["name"]) if isinstance(value["name"], str) else None
	if module is None:
		raise ContractError(f"Unknown page pattern; use one of: {', '.join(sorted(REGISTRY))}")
	return module.expand(value["slots"], ctx)
