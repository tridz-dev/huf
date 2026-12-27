# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The event types Huf emits, and who may see each.

``domain`` decides the read check (``huf.ai.events.access``): ``gateway`` events follow read access to the gateway, ``flow``
events follow flow access, ``templates`` and ``config`` events need integration management.
"""

from __future__ import annotations

EVENT_TYPES: dict[str, dict] = {
	"message.status_changed": {"domain": "gateway", "description": "A message sent through a gateway was sent, delivered, read or failed."},
	"whatsapp_template.status_changed": {"domain": "templates", "description": "Meta reviewed a template, or its quality or category changed."},
	"flow_run.step_entered": {"domain": "flow", "description": "A flow run reached a step."},
	"flow_run.waiting": {"domain": "flow", "description": "A flow run paused and waits for a person, a time or a reply."},
	"flow_run.completed": {"domain": "flow", "description": "A flow run finished."},
	"flow_run.failed": {"domain": "flow", "description": "A flow run failed."},
	"flow_run.not_understood": {"domain": "flow", "description": "An AI router step could not choose a path and took its default (ids and a reason code, never the message)."},
	"conversation.handoff_started": {"domain": "gateway", "description": "A conversation was handed to a person."},
	"conversation.handoff_returned": {"domain": "gateway", "description": "A handed-off conversation went back to the AI."},
	"config.applied": {"domain": "config", "description": "A config apply changed a bundle."},
	"operation.submitted": {"domain": "config", "description": "A config item reached a third party and finishes later."},
	"operation.completed": {"domain": "config", "description": "A submitted operation finished successfully."},
	"operation.failed": {"domain": "config", "description": "A submitted operation was refused or failed."},
}


def domain_of(event_type: str) -> str:
	return EVENT_TYPES.get(event_type, {}).get("domain", "config")
