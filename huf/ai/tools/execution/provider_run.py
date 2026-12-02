"""Container-provider dispatch for ``huf.ai.tools.code_execution``."""

from __future__ import annotations

from huf.ai.tools.execution_sandbox import ExecutionResult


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
