"""Methods split out of executor.py to keep that module within the file-size limit."""

from __future__ import annotations
import asyncio
import logging
from typing import Any
import frappe
from frappe.utils import now_datetime
from huf.ai.subscription import auth_service, session_binding, staging, streaming, telemetry
from huf.ai.subscription.adapters.base import SubscriptionCLIAdapter
from huf.ai.subscription.adapters.claude import ClaudeAdapter
from huf.ai.subscription.adapters.codex import CodexAdapter
from huf.ai.subscription.adapters.gemini import GeminiAdapter
from huf.ai.subscription.errors import SubscriptionError, SubscriptionErrorCode
from huf.ai.subscription.transports.base import ExecutionTransport
from huf.ai.subscription.types import SubscriptionTurnRequest, SubscriptionTurnResult


logger = logging.getLogger("huf.ai.subscription.executor")


class ExecutorParkMixin:
	@staticmethod
	def _park_for_auth(runtime, run_doc, conversation) -> None:
		challenge = auth_service.get_or_create_active_challenge(runtime)
		auth_service.park_run(run_doc.name, challenge["name"])
		ExecutorParkMixin._notify_owner_of_park(runtime, run_doc, conversation, challenge)

		# Emit a realtime event so the frontend knows this run is now waiting
		# on an auth challenge, instead of appearing frozen until it times out.
		# Uses the SAME publish mechanism/channel as every other event in this
		# module (`frappe.publish_realtime` on `conversation:<name>` — see
		# `_emit_run_lifecycle_event` in agent_integration.py for the pattern
		# this mirrors). Built manually rather than via
		# `streaming.map_turn_result_to_realtime_events` because that mapper's
		# "subscription_auth_required" shape (built from a SubscriptionTurnResult)
		# has no `runtime_name` field — and the frontend needs the runtime name
		# to call the auth-challenge APIs — nor does it carry the challenge's
		# public info (verification_url/user_code/mode) the frontend card needs
		# to render.
		if conversation is not None and getattr(conversation, "name", None):
			runtime_name = runtime if isinstance(runtime, str) else runtime.name
			try:
				frappe.publish_realtime(
					event=f"conversation:{conversation.name}",
					message={
						"type": "subscription_auth_required",
						"agent_run_id": run_doc.name,
						"conversation_id": conversation.name,
						"runtime_name": runtime_name,
						"auth_challenge": challenge.get("name"),
						"verification_url": challenge.get("verification_url"),
						"user_code": challenge.get("user_code"),
						"mode": challenge.get("mode"),
					},
					user=frappe.session.user,
				)
			except Exception:
				logger.exception(
					"Failed to publish subscription_auth_required event for run %s", run_doc.name
				)

			# Also emit a STANDARD `agent_run_status` lifecycle event (mirrors
			# `_emit_run_lifecycle_event` in agent_integration.py) with
			# status "Waiting Authentication", so that any code path that only
			# watches ordinary run-status events — not the custom
			# `subscription_auth_required` type above — still learns the run
			# is parked. This matters for two consumers in particular: (1) a
			# frontend socket handler that has not been updated to know about
			# `subscription_auth_required` yet, and (2) the polling/hydration
			# path (`get_agent_run_status`), which reads the Agent Run's
			# `status` column rather than replaying realtime events — that
			# column is already set to "Waiting Authentication" by
			# `auth_service.park_run` above, so this event is purely to avoid
			# making socket-first consumers wait for the poll fallback.
			try:
				frappe.publish_realtime(
					event=f"conversation:{conversation.name}",
					message={
						"type": "agent_run_status",
						"status": "Waiting Authentication",
						"agent_run_id": run_doc.name,
						"conversation_id": conversation.name,
						"agent": getattr(run_doc, "agent", None),
						"sequence": getattr(run_doc, "sequence", None),
						"runtime_name": runtime_name,
					},
					user=frappe.session.user,
				)
			except Exception:
				logger.exception(
					"Failed to publish agent_run_status(Waiting Authentication) event for run %s",
					run_doc.name,
				)

		# CONTRACT (auth_service.park_run docstring / PLAN §75.3): the per-
		# conversation execution lock must be released BEFORE returning —
		# parking can leave the run waiting for an arbitrary (possibly very
		# long) amount of time until the user completes the auth challenge,
		# and no lock may be held across that wait. We deliberately do NOT
		# delete the lock here: `_execute_agent_run`'s callers already release
		# it themselves in a `finally` block on both the direct-execution path
		# (agent_integration.py's direct-override lock) and the queued
		# drainer path (`_run_queued_agent`/`_drain_run`), so releasing it a
		# second time here was both redundant and racy — if resume happens
		# quickly after parking, a fresh acquire could take the lock before
		# this code ran, and deleting it here would then delete a *different*
		# drainer's lock out from under it.
		frappe.db.commit()  # nosemgrep: justified — must persist park state before returning

	@staticmethod
	def _notify_owner_of_park(runtime, run_doc, conversation, challenge: dict[str, Any]) -> None:
		"""
		PLAN.md sec 63.2 "notify runtime owner/designated operator": when a run
		is parked behind a login challenge, let the runtime's owner know a
		conversation is waiting on them, via HUF's existing Notification Log
		mechanism (the same `enqueue_create_notification` helper used for flow
		approval notifications in `flow_engine.py::_send_approval_notifications`
		— reused here rather than inventing a new channel). Best-effort: a
		notification failure must never fail the park itself.
		"""
		owner_user = getattr(runtime, "owner_user", None) if not isinstance(runtime, str) else None
		if not owner_user:
			return

		try:
			from frappe.desk.doctype.notification_log.notification_log import (
				enqueue_create_notification,
			)

			runtime_name = runtime if isinstance(runtime, str) else runtime.name
			conversation_name = getattr(conversation, "name", None) if conversation else None
			subject_target = conversation_name or run_doc.name

			enqueue_create_notification(
				owner_user,
				{
					"type": "Alert",
					"document_type": "Subscription Auth Challenge",
					"document_name": challenge.get("name"),
					"subject": f"Sign-in required for {runtime_name} — conversation {subject_target} is waiting",
					"email_content": (
						f"<p>Agent Run {run_doc.name} is parked waiting on authentication "
						f"for Subscription Runtime {runtime_name}.</p>"
						f"<p>Complete the login challenge ({challenge.get('name')}) to resume it.</p>"
					),
				},
			)
		except Exception:
			logger.exception(
				"Failed to notify owner %s of parked run %s", owner_user, run_doc.name
			)

	@staticmethod
	def _fail(run_doc, conversation, reason: str) -> dict[str, Any]:
		"""Fail the run with an exact, clear (non-sanitized) reason.

		Used for refusals we generated ourselves (tenancy, binding mismatch,
		misconfiguration) where the text is already safe to show verbatim —
		never for provider/CLI output, which must go through `_fail_sanitized`.
		"""
		frappe.db.set_value(
			"Agent Run",
			run_doc.name,
			{"status": "Failed", "response": reason, "end_time": now_datetime()},
			update_modified=True,
		)
		frappe.db.commit()  # nosemgrep: justified — must persist failure state
		if conversation and getattr(conversation, "name", None):
			for event in streaming.map_turn_result_to_realtime_events(
				SubscriptionTurnResult(status="error", final_text=reason, provider_session_id=None),
				run_doc.name,
				conversation.name,
			):
				frappe.publish_realtime(
					event=f"conversation:{conversation.name}", message=event, user=frappe.session.user
				)
		return {
			"success": False,
			"response": reason,
			"agent_run_id": run_doc.name,
			"status": "Failed",
		}

	@staticmethod
	def _fail_sanitized(run_doc, conversation, raw_message: str) -> dict[str, Any]:
		"""Fail the run with a provider-error message run through sanitization.

		Never surfaces raw stderr/secrets (step 10) — reuses `streaming.py`'s
		sanitizer so the same masking rules apply here as to realtime events.
		"""
		sanitized = streaming._sanitize_error_message(raw_message)
		return ExecutorParkMixin._fail(run_doc, conversation, sanitized)
