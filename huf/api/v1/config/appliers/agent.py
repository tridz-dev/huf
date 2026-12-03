"""Agent applier (`kind: Agent`), including skill / MCP / knowledge bindings."""

from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.schemas import FieldSpec, TableSpec

STR, INT, FLOAT, BOOL = FieldSpec("str"), FieldSpec("int"), FieldSpec("float"), FieldSpec("bool")
_MODE = FieldSpec("str", ("Mandatory", "Optional"))


class AgentApplier(Applier):
	kind = "Agent"
	doctype = "Agent"
	name_field = "agent_name"
	scalars = {
		"description": STR,
		"instructions": STR,
		"agent_modality": FieldSpec("str", ("Text", "Voice", "Both")),
		"provider": STR,
		"model": STR,
		"temperature": FLOAT,
		"top_p": FLOAT,
		"disabled": BOOL,
		"allow_chat": BOOL,
		"persist_conversation": BOOL,
		"max_turns": INT,
		"context_strategy": FieldSpec("str", ("Summarize", "FIFO", "None")),
		"history_limit": INT,
	}
	tables = {
		"skills": TableSpec(
			"agent_skill",
			"skill",
			{"skill": STR, "mode": _MODE, "auto_load": BOOL, "priority": INT},
			ref_kind="Skill",
			defaults={"mode": "Optional"},
		),
		"mcpServers": TableSpec(
			"agent_mcp_server",
			"mcp_server",
			{"mcp_server": STR, "enabled": BOOL},
			ref_kind="McpServer",
			defaults={"enabled": 1},
		),
		"knowledge": TableSpec(
			"agent_knowledge",
			"knowledge_source",
			{"knowledge_source": STR, "mode": _MODE, "priority": INT, "max_chunks": INT, "token_budget": INT},
			ref_kind="KnowledgeSource",
			defaults={"mode": "Optional"},
		),
	}
	create_defaults = {"agent_modality": "Text"}
