"""Applier registry. Add a kind by registering an `Applier` subclass here."""

from huf.api.v1.config.appliers.agent import AgentApplier
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.appliers.knowledge_source import KnowledgeSourceApplier
from huf.api.v1.config.appliers.mcp_server import McpServerApplier
from huf.api.v1.config.appliers.skill import SkillApplier

# Dependencies first: referenced kinds are applied before the kinds that bind them.
_REGISTRY: dict[str, Applier] = {}
APPLY_ORDER: list[str] = []


def register(applier: Applier) -> None:
	_REGISTRY[applier.kind] = applier
	if applier.kind not in APPLY_ORDER:
		APPLY_ORDER.append(applier.kind)


def get_applier(kind: str) -> Applier | None:
	return _REGISTRY.get(kind)


def supported_kinds() -> list[str]:
	return list(APPLY_ORDER)


for _cls in (SkillApplier, McpServerApplier, KnowledgeSourceApplier, AgentApplier):
	register(_cls())
