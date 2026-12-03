"""Container-provider dispatch and call timestamps for ``huf.ai.tools.code_execution``."""

from __future__ import annotations

import frappe

from huf.ai.observability import propagation
from huf.ai.tools.execution_sandbox import ExecutionResult

def _stamp_ended(call_name: str) -> None:
	"""Record when the sandboxed call finished (``ended_at``/``duration_ms``). Never raises."""
	try:
		fresh = frappe.get_doc("Agent Tool Call", call_name)
		propagation.finish_tool_call(fresh)
		if fresh.get("ended_at"):
			frappe.db.set_value(
				"Agent Tool Call",
				call_name,
				{"ended_at": fresh.ended_at, "duration_ms": fresh.duration_ms},
				update_modified=False,
			)
	except Exception:  # noqa: BLE001, S110 - telemetry only
		pass




def _provider_workspace(mount: dict | None) -> dict | None:
	if mount and mount.get("backing") == "docker_volume":
		return {"volume": mount["volume"], "mode": mount["mode"]}
	return None


def _run_in_provider(
	provider_name: str,
	run_id: str,
	code: str,
	snapshot: dict,
	limits: dict,
	allowed_modules: list,
	workspace: dict | None = None,
) -> ExecutionResult:
	"""Run via a non-default SandboxProvider (T01-PR10); fails closed, never falls back."""
	from huf.ai.runtime.providers import SandboxRequest, get_provider

	request = SandboxRequest(
		run_id=run_id.replace(" ", "-"),
		code=code,
		limits=limits,
		allowed_modules=allowed_modules,
		network_policy=snapshot.get("network_policy"),
		needs_broker=bool(snapshot.get("permissions")),
		provider_config=snapshot.get("provider_config"),
		workspace=workspace,
	)
	return get_provider(provider_name).run(request)
