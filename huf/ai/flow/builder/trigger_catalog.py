"""What starts a flow, as the Hub flow builder explains it. Pure data and lookups: no database, no session.

A flow is started by a *trigger step* (a node whose type starts with ``trigger.``). There is no separate
trigger setting on Flow Definition: the flow engine reads ``entry`` (the trigger node ids) and the trigger
node's ``config`` from ``definition_json``. The kinds below are the ones the engine dispatches
(``huf.ai.flow.engine.TRIGGER_NODE_TYPES`` plus the chat gateways); the config fields themselves come from
``graph_ir.schema.json`` through ``build_node_schemas``.

Manual runs need no trigger kind of their own: the Run / Test button, ``dry_run_flow`` and a manual start run
the flow from its first trigger, whatever kind it is. ``trigger.unset`` is only the "not chosen yet" placeholder
a new draft starts with, and it cannot run.
"""

from __future__ import annotations

UNSET_TYPE = "trigger.unset"

#: The three chat triggers share GatewayTriggerConfig, which the descriptor generator does not expand.
_GATEWAY_FIELDS = [
	{"name": "gateway", "type": "string", "required": False, "description": "Name of the Gateway record. Required to publish."},
	{
		"name": "entry_policy",
		"type": "select",
		"required": False,
		"options": ["new_run_each_time", "resume_if_waiting", "once_per_member", "one_active_per_member"],
		"description": "What a new message does when the member already has a run.",
	},
]

#: kind -> how a model should use it. ``example`` is a complete, valid config for the builder.
TRIGGER_KINDS = {
	"schedule": {
		"type": "trigger.schedule",
		"summary": "Runs on a timetable (cron).",
		"use_when": "The flow should run at set times: every morning, every Monday, every 15 minutes, once a month.",
		"example": {"cron": "0 9 * * 1-5", "time_zone": "Asia/Kolkata"},
		"notes": "cron has 5 parts: minute hour day month weekday. time_zone is optional (site time zone when absent).",
		"keywords": "cron timer recurring daily weekly hourly interval periodic scheduled every",
	},
	"webhook": {
		"type": "trigger.webhook",
		"summary": "Runs when an outside system calls the flow's URL.",
		"use_when": "Another service should start the flow with an HTTP GET or POST.",
		"example": {"method": "POST"},
		"notes": (
			"The shared secret cannot be set by the builder: open the flow in the canvas, select the webhook trigger "
			"step, set Secret, and save; until then the flow cannot be published. DATA: the request body (JSON or form "
			"fields) is the run's input, so later steps read it as {\"$from\": \"input\"} (the whole payload) or "
			"{\"$from\": \"input.<field>\"} (one field). There is no trigger root: {{trigger.body}}, {\"$from\": "
			"\"trigger.x\"} and {{$json}} resolve to nothing or stay literal text."
		),
		"keywords": "http api url callback incoming external post get",
	},
	"doc-event": {
		"type": "trigger.doc-event",
		"summary": "Runs when a document is created, updated, submitted, cancelled or deleted.",
		"use_when": "The flow should react to a change in a DocType (for example a new Sales Order).",
		"example": {"doctype": "ToDo", "event": "after_insert"},
		"notes": "event is one of after_insert, on_update, on_submit, on_cancel, on_trash. The caller needs read access to the DocType.",
		"keywords": "document doctype record insert update submit cancel delete change created saved",
	},
	"app": {
		"type": "trigger.app",
		"summary": "Started only by the named Huf app.",
		"use_when": "An installed app starts the flow for a member. No event, schedule or webhook starts it.",
		"example": {"app": "my_app"},
		"notes": "Only an app can start this flow.",
		"keywords": "application member",
	},
	"gateway": {
		"type": "trigger.gateway",
		"summary": "Runs when a message arrives on a chat gateway.",
		"use_when": "A chat message on a Gateway record should start the flow.",
		"example": {"gateway": "<gateway name>"},
		"notes": "gateway names a Gateway record; publishing requires it.",
		"keywords": "chat message inbound conversation",
		"fields": _GATEWAY_FIELDS,
	},
	"whatsapp": {
		"type": "trigger.whatsapp",
		"summary": "Runs when a WhatsApp message arrives.",
		"use_when": "An incoming WhatsApp message should start the flow.",
		"example": {"gateway": "<gateway name>"},
		"notes": "gateway names a Gateway record; publishing requires it.",
		"keywords": "chat message inbound",
		"fields": _GATEWAY_FIELDS,
	},
	"telegram": {
		"type": "trigger.telegram",
		"summary": "Runs when a Telegram message arrives.",
		"use_when": "An incoming Telegram message should start the flow.",
		"example": {"gateway": "<gateway name>"},
		"notes": "gateway names a Gateway record; publishing requires it.",
		"keywords": "chat message inbound bot",
		"fields": _GATEWAY_FIELDS,
	},
}

#: Other words a model may use for a kind. Resolved only when unambiguous.
_ALIASES = {
	"cron": "schedule",
	"scheduled": "schedule",
	"timer": "schedule",
	"http": "webhook",
	"doc_event": "doc-event",
	"docevent": "doc-event",
	"document_event": "doc-event",
	"doc event": "doc-event",
}

MANUAL_NOTE = (
	"There is no separate 'manual' trigger. Any flow with a trigger can be started by hand (Run / Test in the "
	"editor, dry_run_flow); pick the trigger that should start it in production. 'trigger.unset' is only the "
	"placeholder of a new draft and cannot run."
)
USAGE_NOTE = (
	"Triggers are steps whose type starts with 'trigger.'. A draft starts with one unset trigger. Pass "
	"create_flow_draft(trigger={kind, config}) or the op set_trigger {kind, config} to replace it, and use the "
	"full type id (for example 'trigger.schedule') in add_node."
)


def kind_of(node_type: str) -> str | None:
	"""``"schedule"`` for ``"trigger.schedule"``; None for anything that is not a known trigger."""
	for kind, spec in TRIGGER_KINDS.items():
		if spec["type"] == node_type:
			return kind
	return None


def resolve_trigger_type(value) -> str | None:
	"""The full trigger type id for ``value`` (a kind like ``schedule``, an alias, or a type id), or None."""
	text = str(value or "").strip().lower()
	if text.startswith("trigger."):
		return text if text != UNSET_TYPE and kind_of(text) else None
	text = _ALIASES.get(text, text)
	spec = TRIGGER_KINDS.get(text)
	return spec["type"] if spec else None


def valid_trigger_types() -> list[str]:
	return [spec["type"] for spec in TRIGGER_KINDS.values()]


def unknown_trigger_message(value) -> str:
	"""The sentence for an unknown or unusable trigger kind: names every valid one."""
	kinds = ", ".join(f"{k} ({s['type']})" for k, s in TRIGGER_KINDS.items())
	text = str(value or "").strip().lower()
	if text in ("manual", "unset", "none", "trigger.unset"):
		return f"{value!r} is not a trigger kind you can set. {MANUAL_NOTE} Valid trigger kinds: {kinds}."
	return f"Unknown trigger kind {value!r}. Valid trigger kinds: {kinds}."


def suggest_step_type(value, known_types) -> str | None:
	"""A type id close to ``value``, for the 'Unknown step type' error (for example ``schedule`` -> ``trigger.schedule``)."""
	trigger = resolve_trigger_type(value)
	if trigger and trigger in known_types:
		return trigger
	text = str(value or "").strip().lower()
	for known in sorted(known_types):
		if known.split(".")[-1] == text or known.replace(".", "_") == text:
			return known
	return None


def trigger_extras(type_id: str) -> dict:
	"""Fields added to a discovery row for a trigger type: kind, how to use it, an example and its output ports."""
	kind = kind_of(type_id)
	if type_id == UNSET_TYPE:
		return {"is_trigger": True, "trigger_kind": None, "notes": "Placeholder of a new draft. It cannot run; replace it.", "output_ports": ["next", "error"]}
	if kind is None:
		return {"is_trigger": type_id.startswith("trigger.")}
	spec = TRIGGER_KINDS[kind]
	return {
		"is_trigger": True,
		"trigger_kind": kind,
		"summary": spec["summary"],
		"use_when": spec["use_when"],
		"example_config": dict(spec["example"]),
		"notes": spec["notes"],
		"output_ports": ["next", "error"],
		"fields": spec.get("fields"),
		"search_text": f"{kind} {spec['keywords']}",
	}


def unknown_step_message(value, suggestion=None) -> str:
	"""The 'Unknown step type' sentence: a close match when there is one, and how triggers are named."""
	near = f" Did you mean '{suggestion}'?" if suggestion else ""
	return (
		f"Unknown step type: {value!r}.{near} Trigger steps are named trigger.<kind>: "
		f"{', '.join(valid_trigger_types())}. list_flow_node_types lists every step type."
	)
