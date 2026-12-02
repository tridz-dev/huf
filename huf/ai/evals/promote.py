"""Promote real conversations and thumbs-down feedback into Evaluation Cases.

Promotion is idempotent per source: a second promotion of the same Agent
Message (or feedback row) into the same dataset returns the existing case.
Cases built from conversations are tagged ``needs_review`` and carry the
expected output as ``unreviewed`` until a human confirms it.
"""

import re

import frappe
from frappe import _

from huf.ai.evals import dataset_io
from huf.ai.record_access import user_can_read_conversation, user_can_read_message
from huf.permissions import SYSTEM_MANAGER, has_capability

CONTEXT_TURNS = 6
CONTEXT_CHARS = 4000
REVIEW_TAG = "needs_review"
ORIGIN_MESSAGE = "Agent Message"
PLAIN_CHANNELS = ("", "web", "desk", "chat")
SECRET_KEY_RE = re.compile(
	r"(password|passwd|secret|token|api[_-]?key|authorization|credential|cookie)", re.I
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)")
_TOKEN_RE = re.compile(r"\b(?:sk|pk|ghp|xox[baprs])[-_][A-Za-z0-9_-]{12,}\b|\b[A-Za-z0-9+/_-]{32,}\b")


def redact_text(text: str | None) -> tuple[str, bool]:
	"""Mask emails, phone numbers and token-like strings. Returns (text, changed)."""
	if not text:
		return text or "", False
	out = _EMAIL_RE.sub("[email]", text)
	out = _PHONE_RE.sub("[phone]", out)
	out = _TOKEN_RE.sub("[token]", out)
	return out, out != text


def strip_secret_args(value):
	"""Recursively drop keys whose name looks like a secret. Never copies secrets into datasets."""
	if isinstance(value, dict):
		return {k: strip_secret_args(v) for k, v in value.items() if not SECRET_KEY_RE.search(str(k))}
	if isinstance(value, list):
		return [strip_secret_args(v) for v in value]
	return value


def _load(doctype: str, source):
	return source if not isinstance(source, str) else frappe.get_doc(doctype, source)


def _gateway_conversation(conversation) -> bool:
	return (conversation.channel or "").strip().lower() not in PLAIN_CHANNELS


def _check_source_read(conversation, message) -> None:
	"""Caller needs read on the conversation; gateway conversations need System Manager."""
	user = frappe.session.user
	if not user_can_read_conversation(conversation, user) or not user_can_read_message(message, user):
		frappe.throw(_("You cannot read the source conversation."), frappe.PermissionError)
	if _gateway_conversation(conversation) and SYSTEM_MANAGER not in frappe.get_roles(user):
		frappe.throw(_("Only System Manager can promote gateway conversations."), frappe.PermissionError)


def _context_messages(message, redact: bool = True) -> list[dict]:
	"""Last user turn and bounded prior context, oldest first."""
	rows = frappe.get_all(
		"Agent Message",
		filters={
			"conversation": message.conversation,
			"conversation_index": ["<", message.conversation_index or 0],
			"kind": "Message",
		},
		fields=["role", "content", "conversation_index"],
		order_by="conversation_index desc",
		limit_page_length=CONTEXT_TURNS,
	)
	budget = CONTEXT_CHARS
	picked: list[dict] = []
	for row in rows:
		text = redact_text(row.content or "")[0] if redact else (row.content or "")
		if budget <= 0:
			break
		text = text[:budget]
		budget -= len(text)
		picked.append({"role": row.role, "content": text})
	return list(reversed(picked))


def _last_user_turn(context: list[dict]) -> str:
	for item in reversed(context):
		if item["role"] == "user":
			return item["content"]
	return ""


def _tool_expectations(message, include_tools: bool) -> list[dict]:
	if not include_tools or not message.agent_run:
		return []
	calls = frappe.get_all(
		"Agent Message",
		filters={"agent_run": message.agent_run, "kind": "Tool Call"},
		fields=["tool_name", "tool_args", "conversation_index"],
		order_by="conversation_index asc",
		limit_page_length=0,
	)
	expected = []
	for call in calls:
		if not call.tool_name:
			continue
		args = call.tool_args
		if isinstance(args, str):
			args = frappe.parse_json(args) if args.strip() else {}
		entry = {"tool": call.tool_name}
		clean = strip_secret_args(args) if isinstance(args, dict) else {}
		if clean:
			entry["args_match"] = clean
		expected.append(entry)
	return expected


def _existing_case(dataset: str, origin_doctype: str, origin_name: str) -> str | None:
	return frappe.db.get_value(
		"Evaluation Case",
		{"dataset": dataset, "origin_doctype": origin_doctype, "origin_name": origin_name},
		"name",
	)


def _insert_case(
	dataset: str,
	*,
	case_id: str,
	origin: str,
	origin_doctype: str,
	origin_name: str,
	context: list[dict],
	expected_output: str,
	tools: list[dict],
	provenance: dict,
	tags: list[str],
) -> str:
	doc = frappe.new_doc("Evaluation Case")
	doc.update(
		{
			"dataset": dataset,
			"case_id": case_id,
			"enabled": 1,
			"schema_version": dataset_io.SCHEMA_VERSION,
			"input_prompt": _last_user_turn(context) or " ",
			"input_context_json": frappe.as_json({"messages": context[:-1] if context else []}),
			"expected_output": expected_output,
			"expected_tool_calls_json": frappe.as_json(tools) if tools else None,
			"tags": " ".join(tags),
			"origin": origin,
			"origin_doctype": origin_doctype,
			"origin_name": origin_name,
			"provenance_json": frappe.as_json(provenance),
		}
	)
	doc.insert()
	return doc.name


def promote_message_to_case(
	agent_message,
	dataset: str,
	include_tools: bool = True,
	redact: bool = True,
	_origin: str = "Conversation",
	_extra_tags: tuple[str, ...] = (),
	_feedback: str | None = None,
) -> dict:
	"""Create (or return the existing) case for an assistant message.

	Returns {"created": bool, "case": name}.
	"""
	message = _load("Agent Message", agent_message)
	if message.kind not in (None, "", "Message") or message.role != "agent":
		frappe.throw(_("Only assistant messages can be promoted."))
	conversation = frappe.get_doc("Agent Conversation", message.conversation)
	_check_source_read(conversation, message)
	dataset_io._check_dataset_write(dataset)

	existing = _existing_case(dataset, ORIGIN_MESSAGE, message.name)
	if existing:
		return {"created": False, "case": existing}

	context = _context_messages(message, redact)
	expected, changed = redact_text(message.content or "") if redact else (message.content or "", False)
	tools = _tool_expectations(message, include_tools)
	provenance = {
		"conversation": message.conversation,
		"run": message.agent_run,
		"message": message.name,
		"feedback": _feedback,
		"promoted_by": frappe.session.user,
		"promoted_at": frappe.utils.now_datetime().isoformat(),
		"redaction_applied": bool(redact and changed),
		"expected_output_status": "unreviewed",
		"needs_review": True,
	}
	case = _insert_case(
		dataset,
		case_id=f"msg-{message.name.lower()}"[:128],
		origin=_origin,
		origin_doctype=ORIGIN_MESSAGE,
		origin_name=message.name,
		context=context,
		expected_output=expected,
		tools=tools,
		provenance=provenance,
		tags=[REVIEW_TAG, *_extra_tags],
	)
	return {"created": True, "case": case}


def promote_feedback_to_case(feedback, dataset: str, include_tools: bool = True, redact: bool = True) -> dict:
	"""Promote a feedback row and its assistant message. Thumbs-down only; deduped per feedback."""
	row = _load("Agent Run Feedback", feedback)
	user = frappe.session.user
	if row.owner != user and not (
		SYSTEM_MANAGER in frappe.get_roles(user) or has_capability(user, "agent.view_all")
	):
		frappe.throw(_("You cannot promote this feedback."), frappe.PermissionError)
	if row.feedback != "Thumbs Down":
		frappe.throw(_("Only thumbs-down feedback can be promoted."))
	if not row.agent_message:
		frappe.throw(_("Feedback has no linked message."))

	# Dedupe is per source message (see promote_message_to_case), so a message promoted
	# directly and later via feedback yields a single case.
	return promote_message_to_case(
		row.agent_message,
		dataset,
		include_tools=include_tools,
		redact=redact,
		_origin="Feedback",
		_extra_tags=("feedback",),
		_feedback=row.name,
	)
