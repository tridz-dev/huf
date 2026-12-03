"""Hardened local Docker provider (T01-PR10).

The ``docker run`` argv is built from a fixed allowlist of flags; the only
variable parts are validated scalars (image from an allowlist, integer limits,
run id). Model/user strings never reach the argv. No host mounts, no docker
socket, no network, read-only root, all capabilities dropped, non-root user.

Site config:
  ``huf_docker_provider_enabled``   1 to allow profiles to use this provider.
  ``huf_docker_image_allowlist``    list of permitted images (required).
  ``huf_docker_default_image``      default image (must be allowlisted).
  ``huf_docker_runtimes``           permitted runtimes, default ["runc", "runsc"].

Limitation: on plain runc the kernel is shared with the host; Untrusted tier is
only as strong as runc until the optional ``runsc`` (gVisor) runtime is used.
"""

from __future__ import annotations

import json
import re
import subprocess
import time

from huf.ai.runtime.providers.base import (
	Capabilities,
	ProviderError,
	ProviderUnavailable,
	SandboxProvider,
	SandboxRequest,
)

LABEL_KEY = "huf.run"
DEFAULT_IMAGE = "python:3.12-slim"
DEFAULT_COMMAND = ("python", "-I", "-")
ALLOWED_RUNTIMES = ("runc", "runsc")
PIDS_LIMIT = 64
TMPFS_SIZE_MB = 64
DEFAULT_WALL_S = 30
DEFAULT_MEMORY_MB = 256
DEFAULT_MAX_OUTPUT = 100_000

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_VOLUME_RE = re.compile(r"^huf-ws-[a-z0-9][a-z0-9_-]{0,62}$")
WORKSPACE_MOUNT = "/workspace"
_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,127}(:[A-Za-z0-9._-]{1,128})?(@sha256:[a-f0-9]{64})?$")


def _conf(key: str, default=None):
	try:
		import frappe

		value = frappe.conf.get(key)
	except Exception:  # noqa: BLE001 - no site context (pure unit use)
		return default
	return default if value is None else value


def provider_enabled() -> bool:
	try:
		return bool(int(_conf("huf_docker_provider_enabled", 0) or 0))
	except (TypeError, ValueError):
		return False


def validate_run_id(run_id: str) -> str:
	if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
		raise ProviderError("Invalid run id.")
	return run_id


def validate_image(image: str | None, allowlist: list | None, default: str | None = None) -> str:
	image = image or default or DEFAULT_IMAGE
	if not isinstance(image, str) or not _IMAGE_RE.fullmatch(image):
		raise ProviderError("Invalid image reference.")
	if not allowlist or image not in allowlist:
		raise ProviderError("Image is not in the docker image allowlist.")
	return image


def _pos_int(value, default: int, cap: int | None = None) -> int:
	try:
		n = int(value or 0)
	except (TypeError, ValueError):
		n = 0
	n = n if n > 0 else default
	return min(n, cap) if cap else n


def build_argv(
	run_id: str,
	image: str,
	limits: dict | None = None,
	runtime: str | None = None,
	command: tuple = DEFAULT_COMMAND,
	docker_bin: str = "docker",
	workspace: dict | None = None,
) -> list[str]:
	"""Pure, deterministic argv builder. ``image``/``run_id`` must be pre-validated."""
	validate_run_id(run_id)
	if not _IMAGE_RE.fullmatch(image or ""):
		raise ProviderError("Invalid image reference.")
	if runtime not in (None, *ALLOWED_RUNTIMES):
		raise ProviderError(f"Runtime not allowed: {runtime!r}")
	limits = limits or {}
	mem = _pos_int(limits.get("max_memory_mb"), DEFAULT_MEMORY_MB)
	argv = [
		docker_bin,
		"run",
		"--rm",
		"-i",
		"--name",
		f"huf-run-{run_id}",
		"--label",
		f"{LABEL_KEY}={run_id}",
		"--network",
		"none",
		"--read-only",
		"--cap-drop",
		"ALL",
		"--security-opt",
		"no-new-privileges",
		"--pids-limit",
		str(PIDS_LIMIT),
		"--memory",
		f"{mem}m",
		"--memory-swap",
		f"{mem}m",
		"--cpus",
		"1",
		"--user",
		"65534:65534",
		"--tmpfs",
		f"/tmp:rw,noexec,nosuid,size={TMPFS_SIZE_MB}m",
		"--workdir",
		"/tmp",
		"--env",
		"HOME=/tmp",
	]
	cpu = _pos_int(limits.get("max_cpu_seconds"), 0)
	if cpu:
		argv += ["--ulimit", f"cpu={cpu}"]
	if workspace:
		volume = workspace.get("volume") or ""
		if not _VOLUME_RE.fullmatch(volume):
			raise ProviderError("Invalid workspace volume name.")
		ro = ",readonly" if workspace.get("mode") == "ro" else ""
		argv += ["--mount", f"type=volume,src={volume},dst={WORKSPACE_MOUNT}{ro}"]
	if runtime:
		argv += ["--runtime", runtime]
	argv += [image, *command]
	return argv


def _docker(args: list[str], timeout: int = 15, docker_bin: str = "docker"):
	try:
		return subprocess.run(
			[docker_bin, *args], capture_output=True, text=True, timeout=timeout, check=False
		)
	except FileNotFoundError as exc:
		raise ProviderUnavailable("docker binary not found") from exc
	except subprocess.TimeoutExpired as exc:
		raise ProviderUnavailable("docker daemon timed out") from exc


class DockerLocalProvider(SandboxProvider):
	name = "docker_local"

	def __init__(self, docker_bin: str = "docker", command: tuple = DEFAULT_COMMAND):
		self.docker_bin = docker_bin
		self.command = command

	def _installed_runtimes(self) -> list[str]:
		proc = _docker(["info", "--format", "{{json .Runtimes}}"], docker_bin=self.docker_bin)
		if proc.returncode != 0:
			raise ProviderUnavailable("docker daemon not reachable")
		try:
			return sorted(json.loads(proc.stdout or "{}"))
		except ValueError:
			return []

	def prepare(self, runtime: str | None = None) -> None:
		if not provider_enabled():
			raise ProviderError("docker_local provider is disabled (huf_docker_provider_enabled=0).")
		installed = self._installed_runtimes()
		if runtime and runtime not in installed:
			raise ProviderError(f"Docker runtime {runtime!r} is not available on this host.")

	def _prepare_volume(self, workspace: dict, image: str) -> None:
		"""Create the named volume and hand it to the sandbox uid (volumes start root-owned)."""
		volume = workspace.get("volume") or ""
		if not _VOLUME_RE.fullmatch(volume):
			raise ProviderError("Invalid workspace volume name.")
		proc = _docker(["volume", "create", volume], docker_bin=self.docker_bin)
		if proc.returncode != 0:
			raise ProviderError("Could not create workspace volume.")
		proc = _docker(
			[
				"run", "--rm", "--network", "none", "--user", "0:0", "--cap-drop", "ALL",
				"--cap-add", "CHOWN", "--security-opt", "no-new-privileges",
				"--mount", f"type=volume,src={volume},dst={WORKSPACE_MOUNT}",
				image, "chown", "65534:65534", WORKSPACE_MOUNT,
			],
			timeout=60,
			docker_bin=self.docker_bin,
		)  # fmt: skip
		if proc.returncode != 0:
			raise ProviderError("Could not prepare workspace volume.")

	def run(self, request: SandboxRequest):
		from huf.ai.tools.execution_sandbox import ExecutionResult

		if request.needs_broker:
			raise ProviderError("docker_local cannot broker Frappe capabilities; profile must have none.")
		self.prepare(request.runtime)
		allowlist = _conf("huf_docker_image_allowlist", []) or []
		image = validate_image(request.image, allowlist, _conf("huf_docker_default_image", DEFAULT_IMAGE))
		if request.workspace:
			self._prepare_volume(request.workspace, image)
		argv = build_argv(
			request.run_id,
			image,
			request.limits,
			request.runtime,
			self.command,
			self.docker_bin,
			workspace=request.workspace,
		)
		limits = request.limits or {}
		wall = _pos_int(limits.get("max_wall_time_s"), DEFAULT_WALL_S)
		max_out = _pos_int(limits.get("max_output_bytes"), DEFAULT_MAX_OUTPUT)
		start = time.monotonic()
		timed_out = False
		proc = subprocess.Popen(  # noqa: S603 - argv built from allowlist only
			argv,
			stdin=subprocess.PIPE,
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			text=True,
		)
		try:
			out, err = proc.communicate(request.code, timeout=wall)
		except subprocess.TimeoutExpired:
			timed_out = True
			self.cancel(request.run_id)
			proc.kill()
			out, err = proc.communicate()
		finally:
			self.cleanup(request.run_id)
		wall_s = time.monotonic() - start
		rc = proc.returncode
		if timed_out:
			status, hit = "Timeout", True
		elif rc == 0:
			status, hit = "Ok", False
		elif rc == 137:
			status, hit = "OOM", True
		else:
			status, hit = "Error", False
		out = out or ""
		truncated = len(out.encode("utf-8", "replace")) > max_out
		if truncated:
			out = out.encode("utf-8", "replace")[:max_out].decode("utf-8", "ignore")
		return ExecutionResult(
			exit_status=status,
			stdout=out,
			stderr=(err or "")[-60000:],
			cpu_s=0.0,
			wall_s=wall_s,
			mem_mb_peak=None,
			output_bytes=len(out.encode("utf-8", "replace")),
			limits_hit=hit,
			output_truncated=truncated,
		)

	def _ids_by_label(self, run_id: str) -> list[str]:
		validate_run_id(run_id)
		proc = _docker(["ps", "-aq", "--filter", f"label={LABEL_KEY}={run_id}"], docker_bin=self.docker_bin)
		return proc.stdout.split() if proc.returncode == 0 else []

	def cancel(self, run_id: str) -> bool:
		ids = self._ids_by_label(run_id)
		for cid in ids:
			_docker(["kill", cid], docker_bin=self.docker_bin)
		return bool(ids)

	def cleanup(self, run_id: str) -> None:
		for cid in self._ids_by_label(run_id):
			_docker(["rm", "-f", cid], docker_bin=self.docker_bin)

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Untrusted",
			network_isolation=True,
			filesystem_isolation=True,
			supports_broker=False,
			supports_cancel=True,
			runtimes=ALLOWED_RUNTIMES,
			notes="Untrusted on plain runc shares the host kernel; use runsc where available.",
		)
