# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Resolve manifest references (tools, knowledge, prompts, MCP servers) to Skill child rows."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

from huf.ai.prompts.lineage import resolve_prompt_link

CATEGORY_DOCTYPE = "Skill Category"
TOOL_DOCTYPE = "Agent Tool Function"
KNOWLEDGE_DOCTYPE = "Knowledge Source"
PROMPT_DOCTYPE = "Agent Prompt"
MCP_DOCTYPE = "MCP Server"


def _resolve_link(
	doctype: str,
	fieldname: str,
	value: str | dict[str, Any] | None,
	warnings: list[str],
) -> str | None:
	"""Resolve a manifest reference to an existing DocType record name."""
	if not value:
		return None

	if isinstance(value, dict):
		lookup = value.get(fieldname) or value.get("name")
	else:
		lookup = str(value)

	if not lookup:
		return None

	if frappe.db.exists(doctype, {fieldname: lookup}):
		return lookup

	# Fallback: try by name (for doctypes where name == field value)
	if frappe.db.exists(doctype, lookup):
		return lookup

	warnings.append(
		_("Referenced {0} '{1}' does not exist; skipping.").format(doctype, lookup)
	)
	return None


def _ensure_category(category_name: str | None) -> str | None:
	"""Ensure the Skill Category exists, creating it if necessary."""
	if not category_name:
		return None

	category_name = str(category_name).strip()
	if frappe.db.exists(CATEGORY_DOCTYPE, category_name):
		return category_name

	try:
		doc = frappe.get_doc(
			{
				"doctype": CATEGORY_DOCTYPE,
				"category_name": category_name,
			}
		)
		doc.insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: new category must persist with the import
	except Exception as e:
		frappe.log_error(
			title="Skill Import",
			message=_("Failed to create Skill Category '{0}': {1}").format(category_name, str(e)),
		)
		return None

	return category_name


def build_link_rows(manifest: dict[str, Any], warnings: list[str]) -> dict[str, list[dict[str, Any]]]:
	"""Build the tools / knowledge / prompts / MCP server child rows for a manifest."""
	skill_tools = []
	for item in manifest.get("tools", []):
		tool_name = _resolve_link(TOOL_DOCTYPE, "tool_name", item, warnings)
		if tool_name:
			row = {"tool": tool_name}
			if isinstance(item, dict):
				row["description"] = item.get("description", "")
				row["required"] = int(item.get("required", 0))
			skill_tools.append(row)

	skill_knowledge = []
	for item in manifest.get("knowledge", []):
		if isinstance(item, dict) and "source" in item and "source_name" not in item:
			item = {**item, "source_name": item.pop("source")}
		source_name = _resolve_link(KNOWLEDGE_DOCTYPE, "source_name", item, warnings)
		if source_name:
			row = {"knowledge_source": source_name}
			if isinstance(item, dict):
				row["mode"] = item.get("mode", "Mandatory")
				row["max_chunks"] = item.get("max_chunks", 5)
				row["token_budget"] = item.get("token_budget", 2000)
			else:
				row["mode"] = "Mandatory"
				row["max_chunks"] = 5
				row["token_budget"] = 2000
			skill_knowledge.append(row)

	skill_prompts = []
	for item in manifest.get("prompts", []):
		prompt_slug = resolve_prompt_link(item, warnings, PROMPT_DOCTYPE)
		if prompt_slug:
			row = {"prompt": prompt_slug}
			if isinstance(item, dict):
				row["usage"] = item.get("usage", "System")
			else:
				row["usage"] = "System"
			skill_prompts.append(row)

	skill_mcp_servers = []
	for item in manifest.get("mcp_servers", []):
		if isinstance(item, dict) and "server" in item and "server_name" not in item:
			item = {**item, "server_name": item.pop("server")}
		server_name = _resolve_link(MCP_DOCTYPE, "server_name", item, warnings)
		if server_name:
			row = {"mcp_server": server_name}
			if isinstance(item, dict):
				row["enabled"] = int(item.get("enabled", 1))
			else:
				row["enabled"] = 1
			skill_mcp_servers.append(row)

	return {
		"skill_tools": skill_tools,
		"skill_knowledge": skill_knowledge,
		"skill_prompts": skill_prompts,
		"skill_mcp_servers": skill_mcp_servers,
	}
