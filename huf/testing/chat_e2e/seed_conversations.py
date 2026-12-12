"""Conversation graph seeding for ``seed`` (kept separate: it is the bulk of the fixture logic).

Documents are inserted directly (not through ``ConversationManager.add_message``) with explicit
``name``, ``owner``, ``creation``, ``conversation_index`` and ``session_id`` so ordering and deep
links are deterministic (see T-003 section 10a). Message DSL (``conversations[].messages``)::

    {"u": "text", "files": ["image"], "run": "ok|failed", "error": "..."}   user turn; opens a run
    {"a": "text"}                                                          agent reply (markdown / <artifact>)
    {"a_scenario": "artifact_multi"}                                       agent reply = text of a mock scenario
    {"tool": "name", "args": {...}, "result": {...}, "status": "Completed|Failed|Started", "error": "..."}
    {"approval": "pending|executed|denied", "tool": "e2e_send_notice", "args": {...}}
    {"audio": "voice", "transcript": "..."}                                user voice note (kind Audio)
    {"generate": {"pairs": 85}}                                            N filler user/agent exchanges
"""

from __future__ import annotations

import json
import os

import frappe
from frappe.utils import add_to_date, now_datetime

from huf.ai.tool_confirmation.hashing import args_hash
from huf.testing.chat_e2e.mock_llm import SCENARIO_DIR

TOKENS_IN, TOKENS_OUT = 120, 40


def _scenario_text(name: str) -> str:
	with open(os.path.join(SCENARIO_DIR, f"{name}.json"), encoding="utf-8") as fh:
		return json.load(fh)["rounds"][-1]["text"]


def _expand(messages: list) -> list:
	out = []
	for m in messages:
		if "generate" in m:
			for i in range(1, m["generate"]["pairs"] + 1):
				out.append({"u": f"Question {i}: what is {i} plus {i}?"})
				out.append({"a": f"Answer {i}: {i} plus {i} is {2 * i}."})
		else:
			out.append(m)
	return out


def _owner_email(cfg: dict, key: str) -> str:
	if key == "Administrator":
		return key
	return next(u["email"] for u in cfg["users"] if u["key"] == key)


def seed_conversations(cfg: dict, files: dict) -> None:
	now = now_datetime()
	project_names = {
		p["project_name"]: frappe.db.get_value("HUF Project", {"project_name": p["project_name"]}, "name")
		for p in cfg["projects"]
	}
	model = cfg["settings"]["hub_model"]
	provider = cfg["settings"]["provider"]
	for conv in cfg["conversations"]:
		owner = _owner_email(cfg, conv.get("owner", "Administrator"))
		cid = conv["id"]
		last = add_to_date(now, minutes=-conv["minutes_ago"])
		messages = _expand(conv.get("messages", []))
		start = add_to_date(last, seconds=-30 * (len(messages) + 1))
		status = conv.get("status", "Active")
		conv_doc = frappe.get_doc(
			{
				"doctype": "Agent Conversation",
				"name": cid,
				"agent": conv["agent"],
				"title": conv["title"],
				"session_id": f"Chat:{owner}",
				"channel": "Chat",
				"status": status,
				"is_active": 0 if status == "Deleted" else 1,
				"model": model,
				"project": project_names.get(conv.get("project")) if conv.get("project") else None,
				"created_at": start,
				"last_activity": last,
				"total_messages": len(messages),
			}
		)
		if status == "Archived":
			conv_doc.archived_at = last
		if status == "Trashed":
			conv_doc.trashed_at = last
		conv_doc.insert(ignore_permissions=True, set_name=cid)
		frappe.db.set_value(
			"Agent Conversation",
			cid,
			{"owner": owner, "creation": start, "modified": last},
			update_modified=False,
		)

		run_name, run_n, idx = None, 0, 0
		for m in messages:
			idx += 1
			ts = add_to_date(start, seconds=30 * idx)
			common = {
				"doctype": "Agent Message",
				"name": f"{cid}-m{idx:03d}",
				"conversation": cid,
				"conversation_index": idx,
				"session_id": f"Chat:{owner}",
				"agent": conv["agent"],
				"provider": provider,
				"model": model,
				"context_policy": "include_full",
				"visibility": "user_visible",
			}
			if "u" in m or "audio" in m:
				run_n += 1
				run_name = f"{cid}-r{run_n}"
				_make_run(cid, run_name, conv["agent"], owner, m, ts, provider, model, files)
				doc = {
					**common,
					"role": "user",
					"kind": "Audio" if "audio" in m else "Message",
					"content": m.get("transcript") or m.get("u") or "",
					"user": owner,
					"record_kind": "message",
					"agent_run": run_name,
				}
				if "audio" in m:
					doc["voice_message"] = frappe.db.get_value("File", files[m["audio"]], "file_url")
					doc["stt_model"] = cfg["settings"]["stt_model"]
				msg = _insert_message(doc, owner, ts)
				for key in m.get("files", []) + ([m["audio"]] if "audio" in m else []):
					frappe.db.set_value(
						"File",
						files[key],
						{"attached_to_doctype": "Agent Message", "attached_to_name": msg.name},
						update_modified=False,
					)
			elif "a" in m or "a_scenario" in m:
				text = m.get("a") or _scenario_text(m["a_scenario"])
				_insert_message(
					{
						**common,
						"role": "agent",
						"kind": "Message",
						"content": text,
						"user": "Agent",
						"is_agent_message": 1,
						"record_kind": "message",
						"agent_run": run_name,
					},
					owner,
					ts,
				)
				if run_name:
					frappe.db.set_value("Agent Run", run_name, "response", text, update_modified=False)
			elif "tool" in m or "approval" in m:
				_make_tool_message(common, m, cid, run_name, idx, owner, ts, conv["agent"])

		for user_key in conv.get("pinned_by", []):
			pin = frappe.get_doc(
				{
					"doctype": "Conversation Pin",
					"user": _owner_email(cfg, user_key),
					"conversation": cid,
					"pinned_at": last,
				}
			)
			pin.insert(ignore_permissions=True)
			frappe.db.set_value(
				"Conversation Pin", pin.name, {"owner": _owner_email(cfg, user_key)}, update_modified=False
			)
	frappe.db.commit()


def _insert_message(doc: dict, owner: str, ts):
	name = doc["name"]
	msg = frappe.get_doc(doc)
	msg.insert(ignore_permissions=True, set_name=name)
	frappe.db.set_value(
		"Agent Message", name, {"owner": owner, "creation": ts, "modified": ts}, update_modified=False
	)
	return msg


def _make_run(cid, run_name, agent, owner, m, ts, provider, model, files):
	failed = m.get("run") == "failed"
	ctx = {"channel_id": "Chat", "files": None, "skip_user_message": False}
	if m.get("files"):
		ctx["files"] = [
			{
				"file_id": files[k],
				"filename": frappe.db.get_value("File", files[k], "file_name"),
				"is_image": int(k == "image"),
			}
			for k in m["files"]
		]
	doc = frappe.get_doc(
		{
			"doctype": "Agent Run",
			"name": run_name,
			"conversation": cid,
			"agent": agent,
			"status": "Failed" if failed else "Success",
			"error_message": m.get("error") if failed else None,
			"prompt": m.get("u") or m.get("transcript"),
			"sequence": int(run_name.rsplit("-r", 1)[1]),
			"execution_mode": "sync",
			"provider_path": "litellm",
			"run_kind": "agent",
			"provider": provider,
			"model": model,
			"start_time": ts,
			"end_time": add_to_date(ts, seconds=3),
			"input_tokens": 0 if failed else TOKENS_IN,
			"output_tokens": 0 if failed else TOKENS_OUT,
			"total_tokens": 0 if failed else TOKENS_IN + TOKENS_OUT,
			"round_count": 0 if failed else 1,
			"runtime_context": json.dumps(ctx),
		}
	)
	doc.insert(ignore_permissions=True, set_name=run_name)
	frappe.db.set_value(
		"Agent Run", run_name, {"owner": owner, "creation": ts, "modified": ts}, update_modified=False
	)


def _make_tool_message(common, m, cid, run_name, idx, owner, ts, agent):
	tool = m["tool"]
	args = json.dumps(m.get("args", {}))
	call_id = f"call_{cid}_{idx:03d}"
	tc_name = f"{cid}-tc{idx:03d}"
	is_approval = "approval" in m
	status = m.get("status", "Completed")
	if is_approval:
		conf_name = f"ATC-E2E-{cid}-{idx:03d}"
		state = m["approval"]
		result = {
			"type": "confirmation_request",
			"id": conf_name,
			"tool": tool,
			"state": "pending",
			"summary": {"action": tool.replace("_", " "), "sample": m.get("args", {}).get("message")},
			"conversation": cid,
			"requires_confirmation": True,
			"denied": True,
			"message": "Awaiting user approval. The action was not executed.",
		}
	elif status == "Failed":
		result = {"error": m.get("error", "intentional fixture failure")}
	else:
		result = m.get("result", {})

	pending = status == "Started"
	result_json = json.dumps(result)
	tc = frappe.get_doc(
		{
			"doctype": "Agent Tool Call",
			"name": tc_name,
			"agent_run": run_name,
			"conversation": cid,
			"tool": tool,
			"tool_args": args,
			"tool_result": None if pending else result_json,
			"status": status if status in ("Started", "Queued", "Failed") else "Completed",
			"error_message": m.get("error") if status == "Failed" else None,
			"call_id": call_id,
		}
	)
	tc.insert(ignore_permissions=True, set_name=tc_name)
	frappe.db.set_value(
		"Agent Tool Call", tc_name, {"owner": owner, "creation": ts, "modified": ts}, update_modified=False
	)

	content = f"Requesting Tool: {tool}\nArguments: {args}"
	if not pending:
		content += f"\n\n**Tool Result:**\n{result_json}"
	_insert_message(
		{
			**common,
			"role": "agent",
			"kind": "Tool Call" if pending else "Tool Result",
			"content": content,
			"user": "Agent",
			"is_agent_message": 1,
			"record_kind": "tool_call" if pending else "tool_result",
			"agent_run": run_name,
			"tool_call": tc_name,
			"tool_name": tool,
			"tool_status": status if status in ("Started", "Queued", "Failed") else "Completed",
			"tool_args": args,
			"tool_call_id": call_id,
			"tool_calls": json.dumps(
				[{"id": call_id, "type": "function", "function": {"name": tool, "arguments": args}}]
			),
			"reference_doctype": None if pending else "Agent Tool Call",
			"reference_name": None if pending else tc_name,
			"context_summary": None if pending else result_json,
		},
		owner,
		ts,
	)

	if is_approval:
		conf = frappe.get_doc(
			{
				"doctype": "Agent Tool Confirmation",
				"user": owner,
				"tool": tool,
				"state": state,
				"conversation": cid,
				"agent_run": run_name,
				"agent": agent,
				"tool_call_id": call_id,
				"expires_at": add_to_date(now_datetime(), days=3650),
				"args_hash": args_hash(m.get("args", {})),
				"summary": json.dumps(result["summary"]),
				"redacted_args": args,
				"raw_args": args,
				"decision": {"executed": "Approved", "denied": "Denied"}.get(state, ""),
			}
		)
		conf.insert(ignore_permissions=True, set_name=conf_name)
		frappe.db.set_value("Agent Tool Confirmation", conf_name, {"owner": owner}, update_modified=False)
