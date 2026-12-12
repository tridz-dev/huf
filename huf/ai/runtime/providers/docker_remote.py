"""Remote Docker provider (T01-PR11): the hardened PR10 container, run over SSH.

Same fixed-flag ``docker run`` argv as ``docker_local`` (built by
``docker_local.build_argv``; only validated scalars vary), executed on a remote
host through an enrolled ``SSH Connection`` (host-key pinned via
``ssh_execution._connect_transport``). The code is fed on stdin. Cancel/timeout
kill the container by label on the remote host (``docker kill`` + ``rm -f``) and
also kill the remote ssh-side process group.

Site config (in addition to the docker_local keys):
  ``huf_docker_provider_enabled``   must be 1.
  ``huf_docker_remote_connection``  default SSH Connection name (else ``request.target``).
"""

from __future__ import annotations

import json
import shlex

from huf.ai.runtime.providers import docker_local as dl
from huf.ai.runtime.providers import runtime_policy as rp
from huf.ai.runtime.providers.base import (
	Capabilities,
	ProviderError,
	ProviderUnavailable,
	SandboxProvider,
	SandboxRequest,
)


class DockerRemoteProvider(SandboxProvider):
	name = "docker_remote"

	def __init__(self, command: tuple = dl.DEFAULT_COMMAND):
		self.command = command

	def _connection_name(self, request_target: str | None) -> str:
		name = request_target or dl._conf("huf_docker_remote_connection")
		if not name or not isinstance(name, str):
			raise ProviderError("docker_remote needs an SSH Connection (request target or huf_docker_remote_connection).")
		return name

	def prepare(self, runtime: str | None = None) -> None:
		if not dl.provider_enabled():
			raise ProviderError("docker_remote provider is disabled (huf_docker_provider_enabled=0).")

	def _transport(self, target: str | None, limits: dict):
		import frappe

		from huf.ai.tools import ssh_execution as ssh

		doc = frappe.get_doc("SSH Connection", self._connection_name(target))
		return ssh._connect_transport(doc, limits)

	def _ssh_limits(self, limits: dict | None) -> dict:
		limits = limits or {}
		wall = dl._pos_int(limits.get("max_wall_time_s"), dl.DEFAULT_WALL_S)
		max_out = dl._pos_int(limits.get("max_output_bytes"), dl.DEFAULT_MAX_OUTPUT)
		return {
			"execution_timeout_seconds": wall,
			"idle_timeout_seconds": wall + 5,
			"stdout_max_bytes": max_out + 1,
			"stderr_max_bytes": 60000,
			"combined_output_max_bytes": max_out + 61000,
			"connection_timeout_seconds": 10,
		}

	def run(self, request: SandboxRequest):
		from huf.ai.tools import ssh_execution as ssh
		from huf.ai.tools.execution_sandbox import ExecutionResult

		if request.needs_broker:
			raise ProviderError("docker_remote cannot broker Frappe capabilities; profile must have none.")
		runtime = dl.effective_runtime_for(request, self.name)
		self.prepare(runtime)
		allowlist = dl._conf("huf_docker_image_allowlist", []) or []
		image = dl.validate_image(request.image, allowlist, dl._conf("huf_docker_default_image", dl.DEFAULT_IMAGE))
		argv = dl.build_argv(request.run_id, image, request.limits, runtime, self.command)
		cmd = shlex.join(argv)
		ssh_limits = self._ssh_limits(request.limits)
		max_out = dl._pos_int((request.limits or {}).get("max_output_bytes"), dl.DEFAULT_MAX_OUTPUT)
		transport, fp, hk = self._transport(request.target, ssh_limits)
		try:
			if runtime:
				self._require_remote_runtime(transport, runtime)
			res = ssh._run_exec_over_transport(
				transport, cmd, ssh_limits, fp, hk, stdin_data=request.code.encode("utf-8")
			)
			if res.exit_status in ("Timeout", "Killed") or res.limits_hit:
				self._label_cleanup(transport, request.run_id)
			else:
				self._label_cleanup(transport, request.run_id, kill=False)
		finally:
			try:
				transport.close()
			except Exception:  # noqa: BLE001
				pass
		rc = res.exit_code
		if res.timed_out or res.idle_timed_out:
			status, hit = "Timeout", True
		elif rc == 0:
			status, hit = "Ok", False
		elif rc == 137:
			status, hit = "OOM", True
		else:
			status, hit = "Error", False
		out = res.stdout or ""
		raw = out.encode("utf-8", "replace")
		truncated = len(raw) > max_out
		if truncated:
			out = raw[:max_out].decode("utf-8", "ignore")
		return ExecutionResult(
			exit_status=status,
			stdout=out,
			stderr=(res.stderr or "")[-60000:],
			cpu_s=0.0,
			wall_s=res.wall_s,
			mem_mb_peak=None,
			output_bytes=len(out.encode("utf-8", "replace")),
			limits_hit=hit or bool(res.limits_hit),
			output_truncated=truncated,
		)

	def _require_remote_runtime(self, transport, runtime: str) -> None:
		"""Fail closed when the remote daemon does not list ``runtime`` (audit event + clear error)."""
		from huf.ai.tools import ssh_execution as ssh

		rc, out = ssh._remote_oneshot(transport, "docker info --format '{{json .Runtimes}}'", timeout=15)
		try:
			installed = sorted(json.loads(out or "{}")) if rc == 0 else []
		except ValueError:
			installed = []
		if runtime not in installed:
			rp.refuse(
				"runtime_unavailable",
				f"Docker runtime {runtime!r} is not available on the remote host.",
				provider=self.name,
				runtime=runtime,
				installed=installed,
			)

	@staticmethod
	def _label_cmds(run_id: str, kill: bool) -> str:
		dl.validate_run_id(run_id)
		flt = shlex.quote(f"label={dl.LABEL_KEY}={run_id}")
		parts = []
		if kill:
			parts.append(f"docker ps -q --filter {flt} | xargs -r docker kill >/dev/null 2>&1")
		parts.append(f"docker ps -aq --filter {flt} | xargs -r docker rm -f >/dev/null 2>&1")
		parts.append(f"docker ps -aq --filter {flt}")
		return "; ".join(parts)

	def _label_cleanup(self, transport, run_id: str, kill: bool = True) -> bool:
		"""Kill/remove by label on the remote host; True when no container survives."""
		from huf.ai.tools import ssh_execution as ssh

		_rc, out = ssh._remote_oneshot(transport, self._label_cmds(run_id, kill), timeout=20)
		return not out.strip()

	def cancel(self, run_id: str, target: str | None = None) -> bool:
		transport = self._transport(target, {"connection_timeout_seconds": 10})[0]
		try:
			return self._label_cleanup(transport, run_id)
		finally:
			transport.close()

	def cleanup(self, run_id: str, target: str | None = None) -> None:
		try:
			self.cancel(run_id, target)
		except (ProviderError, ProviderUnavailable):
			pass

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Untrusted",
			network_isolation=True,
			filesystem_isolation=True,
			supports_broker=False,
			supports_cancel=True,
			runtimes=dl.ALLOWED_RUNTIMES,
			notes="Hardened container on a remote host over a host-key-pinned SSH Connection.",
		)
