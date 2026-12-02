"""SSH provider (T01-PR11): run a shell command on an enrolled ``SSH Connection``.

Trusted tier only. Host-key pinning, allowlists and approvals stay on the
``ssh_execution`` tool path; this provider is the programmatic entry point used by
the provider interface (``SandboxRequest.target`` = SSH Connection name, ``code`` =
the command). On timeout/idle/flood the remote process group is killed and
verified dead (see ``ssh_execution.terminate_remote_group``). ``cancel`` closes the
live channel of an in-flight run and kills its remote group.
"""

from __future__ import annotations

import threading

from huf.ai.runtime.providers.base import (
	Capabilities,
	ProviderError,
	SandboxProvider,
	SandboxRequest,
)

_ACTIVE: dict = {}
_ACTIVE_LOCK = threading.Lock()


def _limits(request: SandboxRequest) -> dict:
	lim = request.limits or {}
	wall = int(lim.get("max_wall_time_s") or 0)
	out = {"max_output_bytes": int(lim.get("max_output_bytes") or 0)}
	if wall > 0:
		out["execution_timeout_seconds"] = wall
	if out["max_output_bytes"] > 0:
		out["stdout_max_bytes"] = out["stderr_max_bytes"] = out["max_output_bytes"]
		out["combined_output_max_bytes"] = out["max_output_bytes"] * 2
	for key in ("connection_timeout_seconds", "idle_timeout_seconds", "remote_kill"):
		if key in lim:
			out[key] = lim[key]
	return out


def to_execution_result(res):
	from huf.ai.tools.execution_sandbox import ExecutionResult

	status = {"Killed": "Killed", "Timeout": "Timeout", "Error": "Error", "Ok": "Ok"}.get(res.exit_status, "Error")
	return ExecutionResult(
		exit_status=status,
		stdout=res.stdout,
		stderr=res.stderr,
		cpu_s=0.0,
		wall_s=res.wall_s,
		mem_mb_peak=None,
		output_bytes=res.output_bytes,
		limits_hit=bool(res.limits_hit),
	)


class SSHProvider(SandboxProvider):
	name = "ssh"

	def _connect(self, request: SandboxRequest, limits: dict):
		import frappe

		from huf.ai.tools import ssh_execution as ssh

		if not request.target:
			raise ProviderError("The ssh provider needs an SSH Connection (SandboxRequest.target).")
		doc = frappe.get_doc("SSH Connection", request.target)
		return ssh._connect_transport(doc, limits)

	def run(self, request: SandboxRequest):
		from huf.ai.tools import ssh_execution as ssh

		if request.needs_broker:
			raise ProviderError("ssh cannot broker Frappe capabilities.")
		limits = _limits(request)
		transport, fingerprint, host_key_type = self._connect(request, limits)
		with _ACTIVE_LOCK:
			_ACTIVE[request.run_id] = {"transport": transport, "cancelled": False}
		try:
			res = ssh._run_exec_over_transport(transport, request.code, limits, fingerprint, host_key_type)
		finally:
			with _ACTIVE_LOCK:
				entry = _ACTIVE.pop(request.run_id, None)
			try:
				transport.close()
			except Exception:  # noqa: BLE001
				pass
		out = to_execution_result(res)
		if entry and entry["cancelled"]:
			out.exit_status = "Killed"
		return out

	def cancel(self, run_id: str) -> bool:
		with _ACTIVE_LOCK:
			entry = _ACTIVE.get(run_id)
			if entry:
				entry["cancelled"] = True
		if not entry:
			return False
		# Closing the transport ends the channel; sshd then HUPs the remote session.
		try:
			entry["transport"].close()
		except Exception:  # noqa: BLE001
			pass
		return True

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Trusted",
			network_isolation=False,
			filesystem_isolation=False,
			supports_broker=False,
			supports_cancel=True,
			notes="Remote shell; Trusted only; host-key pinned; remote process group killed on timeout.",
		)



