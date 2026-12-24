"""Runtime probe endpoints for Subscription CLI runtimes (PLAN.md section 25).

Split from `huf.ai.subscription.api`, whose helpers it reuses through the module so
the adapter builder stays patchable in one place.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

import frappe
from frappe.utils import now_datetime

from huf.ai.subscription import api as _api
from huf.ai.subscription import auth_service
from huf.ai.subscription.brain import broker
from huf.ai.subscription.capabilities import RuntimeCapabilities
from huf.ai.subscription.errors import SubscriptionError
from huf.ai.subscription.types import AuthStatus


def _capabilities_to_normalized_result(
	capabilities: RuntimeCapabilities, auth_status: AuthStatus, runtime
) -> dict[str, Any]:
	"""Build the normalized probe result shape from PLAN.md §25."""
	return {
		"success": True,
		"runtime": runtime.name,
		"cli": runtime.provider_family,
		"version": runtime.get("detected_version"),
		"authenticated": auth_status.state == "ready",
		"session_resume": capabilities.supports_session_resume,
		"structured_output": capabilities.supports_json,
		"streaming": capabilities.supports_stream_json,
		"vision": capabilities.supports_images,
		"usage": capabilities.supports_usage,
		"mcp": capabilities.supports_mcp,
	}


def _persist_probe_result(runtime, capabilities: RuntimeCapabilities, version: str | None, error: str | None):
	values = {
		"last_tested_on": now_datetime(),
		"last_test_status": "Failed" if error else "Success",
		"last_error": error,
		"capabilities_snapshot": frappe.as_json(asdict(capabilities)) if capabilities else None,
	}
	if version:
		values["detected_version"] = version
	frappe.db.set_value("Subscription Runtime", runtime.name, values, update_modified=True)


# What a turn through a person's own computer supports (see ``brain.executor``).
_CONNECTOR_CAPABILITIES = RuntimeCapabilities(
	supports_session_delete=False, supports_json=False, supports_usage=True, supports_model_selection=True
)


def _probe_connector(runtime) -> dict[str, Any]:
	"""Test a connector runtime: nothing runs on the server, so look for the caller's own connector.

	A connector can only connect while its Claude is signed in with a subscription, so online means signed in.
	"""
	from huf.ai.subscription.brain.executor import OFFLINE_MESSAGE

	record = broker.presence(frappe.session.user) or {}
	online = record.get("state") == broker.ONLINE
	error = None if online else OFFLINE_MESSAGE
	version = record.get("cli_version") if online else None
	_persist_probe_result(runtime, _CONNECTOR_CAPABILITIES, version, error)
	state = "ready" if online else "unknown"
	auth_service.mark_runtime_auth_state(runtime, state)
	status = AuthStatus(state=state, account_hint=None, method=None, message=error, checked_at=now_datetime().isoformat())
	result = {**_capabilities_to_normalized_result(_CONNECTOR_CAPABILITIES, status, runtime), "version": version}
	return result if online else {**result, "success": False, "error": error}


def _run_probe(runtime) -> dict[str, Any]:
	"""Run `adapter.probe()` + `adapter.check_auth()` for `runtime` and persist the result.

	Never raises for provider/CLI-level failures — those come back as
	`{"success": False, ...}`. Only permission/lookup errors (already checked
	by the caller before this is invoked) can raise.
	"""
	if runtime.transport_type == "Connector":
		return _probe_connector(runtime)
	adapter = _api._build_adapter(runtime)

	try:
		capabilities = _api._run_async(adapter.probe(runtime))
	except SubscriptionError as exc:
		_persist_probe_result(runtime, RuntimeCapabilities(), None, str(exc))
		return {
			"success": False,
			"runtime": runtime.name,
			"cli": runtime.provider_family,
			"version": None,
			"authenticated": False,
			"session_resume": False,
			"structured_output": False,
			"streaming": False,
			"vision": False,
			"usage": False,
			"mcp": False,
			"error": str(exc),
		}

	# Version detection is adapter-internal (e.g. parsed from `--version`
	# output); adapters don't expose it directly on RuntimeCapabilities, so we
	# best-effort re-derive it the same way `probe()` did if the adapter
	# exposes a helper, otherwise leave it to whatever was already stored.
	version = getattr(adapter, "last_detected_version", None) or runtime.get("detected_version")

	try:
		auth_status = _api._run_async(adapter.check_auth(runtime))
	except SubscriptionError as exc:
		_persist_probe_result(runtime, capabilities, version, str(exc))
		result = _capabilities_to_normalized_result(capabilities, AuthStatus(
			state="unknown", account_hint=None, method=None, message=str(exc), checked_at=now_datetime().isoformat()
		), runtime)
		result["success"] = False
		result["error"] = str(exc)
		return result

	_persist_probe_result(runtime, capabilities, version, None)
	auth_service.mark_runtime_auth_state(
		runtime,
		"ready" if auth_status.state == "ready" else "required",
		account_hint=auth_status.account_hint,
	)
	return _capabilities_to_normalized_result(capabilities, auth_status, runtime)


@frappe.whitelist(methods=["POST"])
def test_subscription_runtime_connection(runtime_name: str) -> dict[str, Any]:
	"""Probe a Subscription CLI runtime (PLAN.md §25).

	Sibling of `huf.ai.local_runtime.test_provider_connection` for the
	"Subscription CLI" `provider_mode` branch — kept as its own function
	rather than folded into that router because the two probes have entirely
	disjoint inputs/outputs (API-key/HTTP probing vs. CLI probing over a
	transport), and `test_provider_connection` is keyed by AI Provider name
	while this is keyed by Subscription Runtime name.

	Returns the normalized shape from PLAN.md §25:
	`{"success", "runtime", "cli", "version", "authenticated", "session_resume",
	"structured_output", "streaming", "vision", "usage", "mcp"}` (plus an
	`"error"` key when `success` is False).
	"""
	runtime = _api._require_runtime_use(runtime_name)
	return _run_probe(runtime)


@frappe.whitelist(methods=["POST"])
def refresh_subscription_runtime_probe(runtime_name: str) -> dict[str, Any]:
	"""Re-run the probe for `runtime_name` and persist the refreshed capability snapshot.

	Identical behavior to `test_subscription_runtime_connection` — kept as a
	separate, explicitly-named endpoint per PLAN.md §25 for callers that want
	to express "refresh the stored snapshot" rather than "test the connection"
	as their intent (e.g. a periodic UI refresh vs. a user-initiated Test
	Connection click).
	"""
	runtime = _api._require_runtime_use(runtime_name)
	return _run_probe(runtime)
