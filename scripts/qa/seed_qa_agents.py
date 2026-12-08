"""Seed a disposable QA site with real-LLM keys and the four QA agents.

Run with the bench python from <bench>/sites (`bench execute` only imports installed apps):

    PYTHONPATH=<dir of this file> ../env/bin/python qa_exec.py SITE seed_qa_agents.run '{"providers": "Google,Anthropic,OpenAI"}'
    PYTHONPATH=<dir of this file> ../env/bin/python qa_exec.py SITE seed_qa_agents.reset

Agents (names are stable, other QA scripts rely on them):

    qa-prompt     prompt only, no tools
    qa-tables     Huf Data Table "QA Items" with view/create/edit/delete access
    qa-tools      Get Document (User), Get List (ToDo), Create Document (ToDo), HTTP GET, run_python
    qa-knowledge  mandatory knowledge source "qa-kb" (sqlite_fts, no embeddings needed)

The first provider in `providers` owns the plain names. Every further provider gets a
copy suffixed with its lower-case name (qa-prompt-anthropic, qa-tables-openai, ...), so one
site can drive all providers from the Try panel. Provider keys are read from the *.env
files in USE_LLM_SECRETS_DIR (huf-ai.env is the one `rts secrets push` ships); values are
never printed. Everything is idempotent.
"""

import json
import os

import frappe

FACT = "The QA codeword is PINEAPPLE-42. The Huf QA office is located in Lisbon. The support phone extension is 7788."
KB_NAME = "qa-kb"
TABLE_NAME = "QA Items"

# provider -> (brand for litellm prefix, env vars holding the key, chat model used by the agents)
PROVIDERS = {
	"Google": ("google", ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "gemini-3-flash-preview"),
	"Anthropic": ("anthropic", ("ANTHROPIC_API_KEY",), "claude-haiku-4-5"),
	"OpenAI": ("openai", ("OPENAI_API_KEY",), "gpt-4o-mini"),
}
ENV_FILES = ("huf-ai.env", "gemini.env", "claude.env", "codex.env")


def _read_keys() -> dict:
	"""Collect provider keys from USE_LLM_SECRETS_DIR (first non-empty value wins)."""
	folder = os.environ.get("USE_LLM_SECRETS_DIR") or os.path.expanduser("~/.config/secrets")
	found = {}
	for fname in ENV_FILES:
		path = os.path.join(folder, fname)
		if not os.path.isfile(path):
			continue
		with open(path) as fh:
			for line in fh:
				line = line.strip()
				if not line or line.startswith("#") or "=" not in line:
					continue
				key, value = line.split("=", 1)
				value = value.strip().strip("'\"")
				if value and key.strip() not in found:
					found[key.strip()] = value
	return found


def seed_providers(providers: list) -> dict:
	"""Create or fill AI Provider + AI Model rows. Returns names only, never key values."""
	keys = _read_keys()
	out = {}
	for name in providers:
		brand, env_vars, model = PROVIDERS[name]
		key = next((keys[v] for v in env_vars if v in keys), "")
		if frappe.db.exists("AI Provider", name):
			doc = frappe.get_doc("AI Provider", name)
			if key and doc.get_password("api_key", raise_exception=False) != key:
				doc.api_key = key
				doc.save(ignore_permissions=True)
		else:
			frappe.get_doc(
				{"doctype": "AI Provider", "provider_name": name, "provider_brand": brand, "api_key": key}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("AI Model", model):
			frappe.get_doc(
				{"doctype": "AI Model", "provider": name, "model_name": model, "modalities": "Text"}
			).insert(ignore_permissions=True)
		out[name] = {"key": "set" if key else "MISSING", "model": model}
	return out


def _agent(base: str, suffix: str, provider: str, instructions: str, **kw):
	agent_name = base + suffix
	if frappe.db.exists("Agent", {"agent_name": agent_name}):
		return frappe.get_doc("Agent", {"agent_name": agent_name})
	doc = frappe.get_doc(
		{
			"doctype": "Agent",
			"agent_name": agent_name,
			"agent_modality": "Text",
			"provider": provider,
			"model": PROVIDERS[provider][2],
			"instructions": instructions,
			"allow_chat": 1,
			"persist_conversation": 1,
			**kw,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def _tool(name: str, **kw) -> str:
	if not frappe.db.exists("Agent Tool Function", name):
		frappe.get_doc(
			{"doctype": "Agent Tool Function", "tool_name": name, "tool_type": "Developer Tools", **kw}
		).insert(ignore_permissions=True)
	return name


def _ensure_table():
	from huf.huf.doctype.huf_data_table import api

	if not frappe.db.exists("Huf Data Table", {"table_name": TABLE_NAME}):
		api.create_data_table(
			TABLE_NAME,
			[
				{"fieldname": "item_name", "label": "Item Name", "fieldtype": "Data", "reqd": 1},
				{"fieldname": "qty", "label": "Qty", "fieldtype": "Int"},
				{"fieldname": "notes", "label": "Notes", "fieldtype": "Small Text"},
			],
			description="QA fixture",
		)
	return api


def _ensure_tools() -> list:
	return [
		_tool(
			"qa_get_user",
			description="Get a User document by name",
			types="Get Document",
			reference_doctype="User",
			required_permission="read",
		),
		_tool(
			"qa_list_todos",
			description="List ToDo records",
			types="Get List",
			reference_doctype="ToDo",
			required_permission="read",
		),
		_tool(
			"qa_create_todo",
			description="Create a ToDo with a description",
			types="Create Document",
			reference_doctype="ToDo",
			required_permission="create",
			parameters=[{"label": "Description", "fieldname": "description", "type": "string", "required": 1}],
		),
		_tool(
			"qa_http_get",
			description="HTTP GET httpbin /get echo endpoint",
			types="GET",
			base_url="https://httpbin.org",
			http_method="GET",
			http_path_template="/get",
		),
		"run_python",
	]


def _ensure_kb():
	if frappe.db.exists("Knowledge Source", {"source_name": KB_NAME}):
		return frappe.get_doc("Knowledge Source", {"source_name": KB_NAME})
	ks = frappe.get_doc(
		{
			"doctype": "Knowledge Source",
			"source_name": KB_NAME,
			"knowledge_type": "sqlite_fts",
			"scope": "Site",
			"storage_mode": "Frappe File",
		}
	).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Knowledge Input",
			"knowledge_source": ks.name,
			"input_type": "Text",
			"title": "QA facts",
			"text": FACT,
		}
	).insert(ignore_permissions=True)
	return ks


def run(providers: str = "Google") -> dict:
	"""Seed providers, the QA Items table, tools, the knowledge source and the four agents."""
	frappe.set_user("Administrator")
	plist = [p.strip() for p in providers.split(",") if p.strip()]
	unknown = [p for p in plist if p not in PROVIDERS]
	if unknown or not plist:
		raise ValueError(f"providers must be a comma list of {sorted(PROVIDERS)}, got {providers!r}")
	out = {"providers": seed_providers(plist), "agents": {}}
	api = _ensure_table()
	tool_names = _ensure_tools()
	ks = _ensure_kb()
	for i, provider in enumerate(plist):
		sfx = "" if i == 0 else "-" + provider.lower()
		prompt = _agent("qa-prompt", sfx, provider, "You are a terse QA assistant. Answer in one short sentence. Never use tools.")
		tables = _agent(
			"qa-tables",
			sfx,
			provider,
			"You manage the QA Items table. Use the tools to list, create, update and delete records. Report results briefly.",
		)
		api.set_table_agent_access(TABLE_NAME, tables.name, ["view", "create", "edit", "delete"])
		tools = _agent(
			"qa-tools",
			sfx,
			provider,
			"You have utility tools. Use them when asked: get a document, list documents, HTTP GET, run python. Be brief.",
		)
		have = {r.tool for r in tools.agent_tool}
		for tname in tool_names:
			if tname not in have and frappe.db.exists("Agent Tool Function", tname):
				tools.append("agent_tool", {"tool": tname})
		tools.save(ignore_permissions=True)
		kn = _agent("qa-knowledge", sfx, provider, "Answer questions using the knowledge base. If it lacks the answer, say so.")
		if not kn.agent_knowledge:
			kn.append("agent_knowledge", {"knowledge_source": ks.name, "mode": "Mandatory", "enabled": 1})
			kn.save(ignore_permissions=True)
		for a in (prompt, tables, tools, kn):
			out["agents"][a.name] = {"provider": provider, "model": a.model}
	frappe.db.commit()
	out["knowledge"] = {"source": ks.name, "status": ks.status}
	print("QA_SEED::" + json.dumps(out, default=str))
	return out


def reset() -> dict:
	"""Delete test-data leftovers (runs, conversations, approvals, ToDos, QA Items rows).

	Only runs on a site that has allow_tests on and a *.localhost name, so it cannot wipe a real site.
	Agents, tools, the table definition, the knowledge source and provider keys are kept.
	"""
	frappe.set_user("Administrator")
	site = frappe.local.site
	if not (site.endswith(".localhost") and frappe.conf.get("allow_tests")):
		raise RuntimeError(f"refusing to reset {site}: needs a *.localhost site with allow_tests on")
	agents = frappe.get_all("Agent", filters={"agent_name": ["like", "qa-%"]}, pluck="name")
	counts = {}

	def wipe(doctype, filters=None):
		if not frappe.db.exists("DocType", doctype):
			return
		names = frappe.get_all(doctype, filters=filters or {}, pluck="name", limit=0)
		for name in names:
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, delete_permanently=True)
		counts[doctype] = len(names)

	if agents:
		runs = frappe.get_all("Agent Run", filters={"agent": ["in", agents]}, pluck="name", limit=0)
		convs = frappe.get_all("Agent Conversation", filters={"agent": ["in", agents]}, pluck="name", limit=0)
		wipe("Agent Tool Confirmation", {"agent": ["in", agents]})
		for dt, field, vals in (
			("Agent Tool Call", "agent_run", runs),
			("Agent Message", "conversation", convs),
			("Agent Run", "name", runs),
			("Agent Conversation", "name", convs),
		):
			if vals:
				wipe(dt, {field: ["in", vals]})
	table = frappe.db.get_value("Huf Data Table", {"table_name": TABLE_NAME}, "doctype_name") or "HF QA Items"
	wipe(table)
	wipe("ToDo")
	frappe.db.commit()
	print("QA_RESET::" + json.dumps(counts))
	return counts
