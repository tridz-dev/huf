"""Deterministic chat fixtures for the chat E2E harness (test benches only).

Commands (run on a developer-mode ``*.localhost`` site (or one with ``huf_e2e_mock_llm`` set; else pass ``force=1``))::

    bench --site harness.localhost execute huf.testing.chat_e2e.seed.reset
    bench --site harness.localhost execute huf.testing.chat_e2e.seed.seed

* ``reset``: deletes ALL chat data on the site (conversations, messages, runs,
  tool calls, confirmations, artifacts, pins, feedback, their attached files)
  and every entity the fixture creates (users, agents, tools, projects, ...).
* ``seed``: idempotent. Removes the fixture's own rows, then recreates them
  from ``fixtures/chat_seed.json``. Calling it twice yields the same state.
  Document names are fixed (``e2e-conv-*``) so deep links are stable.
  Times are relative to the moment ``seed`` runs (``minutes_ago``) so
  "Today / Yesterday" grouping in the UI stays meaningful; content is fixed.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager

import frappe
from frappe.utils import add_to_date, now_datetime

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fixtures")
SEED_FILE = os.path.join(FIXTURE_DIR, "chat_seed.json")

# Doctypes holding chat data, deleted by reset() (children before parents is not
# needed: rows are removed with raw deletes, no link checks).
CHAT_DOCTYPES = [
	"Artifact",
	"Agent Tool Confirmation",
	"Agent Tool Call",
	"Agent Run Feedback",
	"Conversation Pin",
	"Agent Message",
	"Agent Run",
	"Agent Conversation",
]


@contextmanager
def _skip_slow_background_jobs():
	"""Drop the background link sweeps / contact creation that deleting and inserting fixtures enqueue."""
	real = frappe.enqueue
	skipped = ("delete_dynamic_links", "create_contact", "process_single_input")

	def enqueue(method, *args, **kwargs):
		name = method if isinstance(method, str) else getattr(method, "__name__", "")
		if name.rsplit(".", 1)[-1] in skipped:
			return None
		return real(method, *args, **kwargs)

	frappe.enqueue = enqueue
	try:
		yield
	finally:
		frappe.enqueue = real


def _drop_queued_knowledge_indexing() -> int:
	"""Remove this site's queued Knowledge Input index jobs.

	The ~280 bundled ERPNext-docs Knowledge Inputs are created and enqueued by `bench migrate`
	(`after_migrate` -> `seed_erpnext_knowledge`), not by the chat seed. Each job takes about 5 s,
	so they starve the single worker that queue-first chat runs need. The chat harness never uses
	knowledge search, so reset/seed cancel whatever is still queued (a running job finishes).
	"""
	from frappe.utils.background_jobs import get_queues

	dropped = 0
	for queue in get_queues():
		for job in list(queue.jobs):
			kw = job.kwargs or {}
			if kw.get("site") != frappe.local.site:
				continue
			method = kw.get("method")
			name = method if isinstance(method, str) else getattr(method, "__name__", "")
			if name.rsplit(".", 1)[-1] == "process_single_input":
				job.delete()
				dropped += 1
	return dropped


def _load() -> dict:
	with open(SEED_FILE, encoding="utf-8") as fh:
		return json.load(fh)


def _guard(force) -> None:
	is_local_dev_site = bool(frappe.conf.get("developer_mode")) and str(frappe.local.site).endswith(
		".localhost"
	)
	if not (frappe.conf.get("huf_e2e_mock_llm") or is_local_dev_site or force):
		frappe.throw(
			"Refusing to touch chat data: not a *.localhost developer site and huf_e2e_mock_llm is not set (pass force=1 to override)."
		)


# --------------------------------------------------------------------------
# reset
# --------------------------------------------------------------------------


def reset(force=0):
	"""Delete all chat data and every fixture-created entity."""
	_guard(force)
	cfg = _load()
	with _skip_slow_background_jobs():
		dropped = _drop_queued_knowledge_indexing()
		_delete_chat_data()
		_delete_fixture_entities(cfg)
	frappe.db.commit()
	print(f"reset: done (dropped {dropped} queued knowledge index jobs)")


def _delete_chat_data() -> None:
	for dt in CHAT_DOCTYPES:
		if frappe.db.table_exists(dt):
			frappe.db.delete(dt)
	# Files attached to chat docs (attachments) and fixture files.
	for name in frappe.get_all(
		"File",
		filters={"attached_to_doctype": ["in", ["Agent Message", "Agent Conversation", "Agent Run"]]},
		pluck="name",
	):
		_delete_file(name)
	for name in frappe.get_all("File", filters={"file_name": ["like", "e2e-%"]}, pluck="name"):
		_delete_file(name)


def _delete_file(name: str) -> None:
	"""Remove a File row and its blob directly (frappe.delete_doc queues a slow background link sweep)."""
	row = frappe.db.get_value("File", name, ["file_url", "is_private", "is_folder"], as_dict=True)
	if row and row.file_url and not row.is_folder:
		path = frappe.get_site_path(
			"private" if row.is_private else "public", "files", row.file_url.rsplit("/", 1)[1]
		)
		try:
			os.remove(path)
		except OSError:
			pass
	frappe.db.delete("File", {"name": name})


def _delete_fixture_entities(cfg: dict) -> None:
	for agent in cfg["agents"]:
		name = agent["agent_name"]
		frappe.db.delete("Agent Procedure Binding", {"agent": name})
		frappe.db.delete("Agent Tool", {"parent": name, "parenttype": "Agent"})
		if frappe.db.exists("Agent", name):
			frappe.delete_doc("Agent", name, force=1, ignore_permissions=True)
	for proc in cfg["procedures"]:
		for name in frappe.get_all(
			"Agent Procedure", filters={"procedure_id": proc["procedure_id"]}, pluck="name"
		):
			frappe.db.delete("Agent Procedure Binding", {"procedure": name})
			frappe.db.delete("Agent Procedure", {"name": name})
	for proj in cfg["projects"]:
		for name in frappe.get_all(
			"HUF Project", filters={"project_name": proj["project_name"]}, pluck="name"
		):
			frappe.delete_doc("HUF Project", name, force=1, ignore_permissions=True)
	for tool in cfg["tools"]:
		if tool["tool_name"].startswith("e2e_") and frappe.db.exists(
			"Agent Tool Function", tool["tool_name"]
		):
			frappe.delete_doc("Agent Tool Function", tool["tool_name"], force=1, ignore_permissions=True)
	for user in cfg["users"]:
		email = user["email"]
		if frappe.db.exists("Huf User Role", {"user": email}):
			frappe.db.delete("Huf User Role", {"user": email})
		if frappe.db.exists("User", email):
			frappe.delete_doc("User", email, force=1, ignore_permissions=True)
	for role in cfg["huf_roles"]:
		if frappe.db.exists("Huf Role", role["role_name"]):
			frappe.delete_doc("Huf Role", role["role_name"], force=1, ignore_permissions=True)


# --------------------------------------------------------------------------
# seed
# --------------------------------------------------------------------------


def seed(force=0):
	"""Idempotent: recreate all fixture data."""
	_guard(force)
	cfg = _load()
	frappe.set_user("Administrator")
	frappe.flags.huf_skip_default_roles = True
	try:
		with _skip_slow_background_jobs():
			dropped = _drop_queued_knowledge_indexing()
			_delete_chat_data()
			_delete_fixture_entities(cfg)
			_configure_site(cfg)
			_seed_roles_and_users(cfg)
			_seed_tools(cfg)
			procedures = _seed_procedures(cfg)
			_seed_agents(cfg, procedures)
			_seed_projects(cfg)
			files = _seed_files(cfg)
			from huf.testing.chat_e2e import seed_conversations

			seed_conversations.seed_conversations(cfg, files)
	finally:
		frappe.flags.huf_skip_default_roles = False
	frappe.db.commit()
	frappe.clear_cache()
	print(f"seed: done (dropped {dropped} queued knowledge index jobs)")


def _configure_site(cfg: dict) -> None:
	from frappe.installer import update_site_config

	for key, value in cfg["settings"]["site_config"].items():
		update_site_config(key, value)
		frappe.conf[key] = value

	# Dummy key: the provider save hook enables/points the Hub Orchestrator at a keyed provider.
	s = cfg["settings"]
	provider = frappe.get_doc("AI Provider", s["provider"])
	provider.api_key = s["dummy_api_key"]
	provider.save(ignore_permissions=True)
	frappe.db.set_value(
		"Agent",
		"Hub Orchestrator",
		{"provider": s["provider"], "model": s["hub_model"], "disabled": 0},
	)


def _seed_roles_and_users(cfg: dict) -> None:
	password = frappe.conf.get("huf_e2e_user_password") or cfg["settings"]["default_user_password"]
	for role in cfg["huf_roles"]:
		doc = frappe.get_doc(
			{
				"doctype": "Huf Role",
				"role_name": role["role_name"],
				"description": role["description"],
				"frappe_role": role["frappe_role"],
				"role_weight": role["role_weight"],
				"permissions": [{"capability": c} for c in role["capabilities"]],
			}
		)
		doc.insert(ignore_permissions=True)
	for user in cfg["users"]:
		doc = frappe.get_doc(
			{
				"doctype": "User",
				"email": user["email"],
				"first_name": user["first_name"],
				"last_name": user["last_name"],
				"enabled": 1,
				"user_type": "System User",
				"send_welcome_email": 0,
				"new_password": password,
			}
		)
		doc.flags.no_welcome_mail = True
		doc.insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "Huf User Role", "user": user["email"], "huf_role": user["huf_role"], "enabled": 1}
		).insert(ignore_permissions=True)
		from huf.permissions import _bust_cache

		_bust_cache(user["email"])


def _seed_tools(cfg: dict) -> None:
	from huf.testing import factories

	for tool in cfg["tools"]:
		if frappe.db.exists("Agent Tool Function", tool["tool_name"]):
			continue
		spec = factories.TEST_TOOL_SPEC_BUILDERS[tool["builder"]](tool_name=tool["tool_name"])
		spec.update(tool.get("overrides", {}))
		spec.pop("doctype", None)
		name = spec.pop("tool_name")
		factories.make_agent_tool_function(tool_name=name, **spec)


def _seed_procedures(cfg: dict) -> dict:
	names = {}
	for proc in cfg["procedures"]:
		graph = {
			"schema_version": "1.0.0",
			"profile": "procedure",
			"entry": "n1",
			"nodes": [
				{"id": "n1", "type": "tool.call", "config": {"tool_id": proc["tool_id"]}, "next": "n2"},
				{"id": "n2", "type": "output", "config": {"value": {"$from": "n1.result"}}},
			],
			"contract": {
				"input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}},
				"output_schema": {"type": "object"},
				"applies_when": [],
				"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
				"limits": {
					"max_nodes": 10,
					"max_rows": 100,
					"max_output_bytes": 10000,
					"max_parallel_calls": 1,
					"max_foreach_iterations": 1,
					"max_external_calls": 1,
					"max_writes": 0,
					"max_wall_time_ms": 5000,
					"fail_closed": True,
				},
			},
		}
		if frappe.flags.currently_saving is None:
			frappe.flags.currently_saving = []
		doc = frappe.get_doc(
			{
				"doctype": "Agent Procedure",
				"procedure_id": proc["procedure_id"],
				"procedure_name": proc["procedure_name"],
				"definition_json": frappe.as_json(graph),
				"is_read_only": 1,
				"status": "Active",
			}
		)
		doc.insert(ignore_permissions=True)
		names[proc["procedure_id"]] = doc.name
	return names


def _seed_agents(cfg: dict, procedures: dict) -> None:
	s = cfg["settings"]
	for a in cfg["agents"]:
		doc = frappe.get_doc(
			{
				"doctype": "Agent",
				"agent_name": a["agent_name"],
				"description": a.get("description"),
				"instructions": a["instructions"],
				"provider": s["provider"],
				"model": s["hub_model"],
				"allow_chat": 1,
				"allow_all_users": a.get("allow_all_users", 0),
				"run_immediately": a.get("run_immediately", 0),
				"allow_file_upload": 1,
				"allow_rich_elements": 1,
				"allow_document_artifacts": 1,
				"show_tool_execution_details": 1,
				"stt_model": s["stt_model"] if a.get("stt") else None,
			}
		)
		for t in a.get("tools", []):
			doc.append("agent_tool", {"tool": t})
		for key in a.get("allowed_users", []):
			email = next(u["email"] for u in cfg["users"] if u["key"] == key)
			doc.append("allowed_users", {"user": email})
		doc.insert(ignore_permissions=True)
		for proc_id in a.get("procedures", []):
			try:
				frappe.get_doc(
					{
						"doctype": "Agent Procedure Binding",
						"agent": a["agent_name"],
						"procedure": procedures[proc_id],
						"enabled": 1,
					}
				).insert(ignore_permissions=True)
			except Exception as exc:  # noqa: BLE001
				print(f"seed: procedure binding skipped for {a['agent_name']}: {exc}")


def _seed_projects(cfg: dict) -> None:
	for p in cfg["projects"]:
		frappe.get_doc(
			{
				"doctype": "HUF Project",
				"project_name": p["project_name"],
				"status": p["status"],
				"default_agent": p["default_agent"],
				"description": p["description"],
				"instructions": p["instructions"],
			}
		).insert(ignore_permissions=True)


def _seed_files(cfg: dict) -> dict:
	"""Create File docs from fixtures/files. Returns {key: File name}."""
	out = {}
	for f in cfg["files"]:
		with open(os.path.join(FIXTURE_DIR, "files", f["filename"]), "rb") as fh:
			content = fh.read()
		doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f["filename"],
				"content": content,
				"is_private": 1,
			}
		)
		doc.insert(ignore_permissions=True)
		out[f["key"]] = doc.name
	return out


def minutes_ago(n: float):
	return add_to_date(now_datetime(), minutes=-n)


def summary():
	"""Print row counts and a content digest (identical across repeated seeds, timestamps excluded)."""
	import hashlib

	digest = hashlib.sha1(usedforsecurity=False)
	rows = {}
	for dt, fields in (
		(
			"Agent Conversation",
			["name", "owner", "agent", "title", "status", "project", "total_messages", "session_id"],
		),
		(
			"Agent Message",
			[
				"name",
				"owner",
				"conversation",
				"conversation_index",
				"role",
				"kind",
				"content",
				"tool_status",
				"agent_run",
			],
		),
		("Agent Run", ["name", "owner", "conversation", "status", "error_message", "response"]),
		("Agent Tool Call", ["name", "conversation", "tool", "status"]),
		("Agent Tool Confirmation", ["name", "state", "conversation"]),
		("Conversation Pin", ["user", "conversation"]),
		("Artifact", ["conversation", "artifact_type", "title", "message_index"]),
		("HUF Project", ["project_name", "status"]),
	):
		data = frappe.get_all(
			dt, fields=fields, order_by=f"{fields[0]} asc, {fields[1]} asc", limit_page_length=0
		)
		rows[dt] = len(data)
		for row in data:  # HUF Project names are random hashes: compare by project_name
			if row.get("project"):
				row["project"] = frappe.db.get_value("HUF Project", row["project"], "project_name")
		blob = json.dumps(data, default=str, sort_keys=True).encode()
		digest.update(blob)
	rows["Agent (E2E)"] = frappe.db.count("Agent", {"agent_name": ["like", "E2E %"]})
	rows["File (e2e-)"] = frappe.db.count("File", {"file_name": ["like", "e2e-%"]})
	print(json.dumps(rows))
	print("digest", digest.hexdigest())
