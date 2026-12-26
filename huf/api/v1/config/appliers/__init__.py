"""Applier registry. Add a kind by registering an `Applier` subclass here.

A kind owned by a feature package (WhatsApp, ...) is registered by that package: it lists its appliers in
`APPLIERS` in the module named in `FEATURE_KIND_MODULES`, so core never imports the feature by name.
"""

import importlib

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


# (feature package under huf.ai, module path inside it). Applied after the core kinds so they may reference them.
FEATURE_KIND_MODULES = (("whatsapp", "setup.config_kinds"), ("data_tables", "config_kind"), ("flow", "config.kind"), ("solutions", "config.kinds"), ("channels", "automation.rules_kind"), ("whatsapp", "setup.template_kinds"), ("whatsapp", "setup.form_kinds"))

for _feature, _module in FEATURE_KIND_MODULES:
	for _cls in importlib.import_module(f"huf.ai.{_feature}.{_module}").APPLIERS:
		register(_cls())
