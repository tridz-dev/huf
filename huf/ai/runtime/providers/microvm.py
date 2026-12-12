"""MicroVM provider: the hardened container argv run under a Kata runtime.

Each run is one container started with ``--runtime kata*``, so the container
runtime puts it in its own lightweight VM with its own guest kernel. The argv,
the image allowlist, the label based cancel/cleanup and the result mapping are
the ``docker_local`` ones; this class adds capability probing and the
fail-closed gates. No new daemon: it needs only a Docker daemon that has a Kata
runtime registered.

Untrusted only. A profile that selects this provider must be Untrusted, and a
run whose snapshot tier is anything else is refused here regardless of
``huf_enforce_isolation_tier``.

Site config:
  ``huf_microvm_provider_enabled``  1 to allow profiles to use this provider.
  ``huf_microvm_image_allowlist``   permitted images / templates (required).
  ``huf_microvm_default_image``     default image (must be allowlisted).
  ``huf_microvm_runtime``           default Kata runtime name, default "kata".

Profile ``provider_config`` JSON (all optional):
  template / image   image reference from the allowlist
  runtime            one of ``KATA_RUNTIMES``
  cpu                vCPUs, 1..8 (default 1)
  memory_mb          guest memory, positive int (default: profile limit)
  idle_timeout_s     upper bound on how long one VM may run; VMs are not reused
  network            only "none" (default); egress cannot be allowed

Not verified: live VM execution needs a host with Kata and /dev/kvm. Argv,
probing and every refusal path are unit tested with a faked docker CLI.
"""

from __future__ import annotations

import json

from huf.ai.runtime.providers import docker_local as dl
from huf.ai.runtime.providers import runtime_policy as rp
from huf.ai.runtime.providers.base import Capabilities, ProviderError, SandboxRequest

CONFIG_KEYS = {"template", "image", "runtime", "cpu", "memory_mb", "idle_timeout_s", "network"}
DEFAULT_RUNTIME = "kata"
MAX_CPU = 8
UNTRUSTED = "Untrusted"


def parse_config(raw) -> dict:
	"""Validate a profile ``provider_config``. Raises ``ProviderError``."""
	if not raw:
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError as exc:
			raise ProviderError("provider_config must be valid JSON.") from exc
	if not isinstance(raw, dict):
		raise ProviderError("provider_config must be a JSON object.")
	unknown = set(raw) - CONFIG_KEYS
	if unknown:
		raise ProviderError(f"Unknown provider_config keys: {sorted(unknown)}")
	cfg = dict(raw)
	if "template" in cfg and "image" in cfg and cfg["template"] != cfg["image"]:
		raise ProviderError("provider_config: set either template or image, not both.")
	image = cfg.get("template", cfg.get("image"))
	if image is not None and not (isinstance(image, str) and dl._IMAGE_RE.fullmatch(image)):
		raise ProviderError("provider_config: invalid image reference.")
	if "runtime" in cfg and cfg["runtime"] not in rp.KATA_RUNTIMES:
		raise ProviderError(f"provider_config.runtime must be one of {list(rp.KATA_RUNTIMES)}.")
	for key in ("cpu", "memory_mb", "idle_timeout_s"):
		if key in cfg and (isinstance(cfg[key], bool) or not isinstance(cfg[key], int) or cfg[key] <= 0):
			raise ProviderError(f"provider_config.{key} must be a positive integer.")
	if cfg.get("cpu", 1) > MAX_CPU:
		raise ProviderError(f"provider_config.cpu must be at most {MAX_CPU}.")
	if cfg.get("network", "none") != "none":
		raise ProviderError("MicroVM runs have no network; provider_config.network must be 'none'.")
	return cfg


def validate_profile(provider_config, network_policy=None, isolation_tier=None) -> dict:
	"""Profile-save check: valid config, Untrusted tier, no unenforceable network policy."""
	if isolation_tier is not None and str(isolation_tier) != UNTRUSTED:
		raise ProviderError("The microvm provider only runs Untrusted profiles.")
	if network_policy:
		raise ProviderError(
			"The microvm provider cannot apply a Network Access Policy (VMs have no network); "
			"clear the profile's network policy."
		)
	return parse_config(provider_config)


def _microvm_enabled() -> bool:
	try:
		return bool(int(dl._conf("huf_microvm_provider_enabled", 0) or 0))
	except (TypeError, ValueError):
		return False


class MicroVMProvider(dl.DockerLocalProvider):
	name = "microvm"

	def probe(self) -> dict:
		"""Capability probe (docker info + /dev/kvm); raises ``ProviderUnavailable`` without a daemon."""
		return rp.probe(self._installed_runtimes())

	def prepare(self, runtime: str | None = None) -> None:
		if not _microvm_enabled():
			raise ProviderError("microvm provider is disabled (huf_microvm_provider_enabled=0).")
		runtime = runtime or dl._conf("huf_microvm_runtime", DEFAULT_RUNTIME)
		if runtime not in rp.KATA_RUNTIMES:
			raise ProviderError(f"microvm runtime must be one of {list(rp.KATA_RUNTIMES)}.")
		caps = self.probe()
		if runtime not in caps["installed"]:
			rp.refuse(
				"microvm_runtime_unavailable",
				f"MicroVM runtime {runtime!r} is not installed on this host; refusing to run without a VM boundary.",
				provider=self.name,
				runtime=runtime,
				installed=caps["installed"],
			)
		if not caps["kvm_device"]:
			rp.refuse(
				"microvm_kvm_unavailable",
				f"{rp.KVM_DEVICE} is not available on this host; refusing to run without hardware virtualisation.",
				provider=self.name,
				runtime=runtime,
			)

	def run(self, request: SandboxRequest):
		if str(request.isolation_tier) != UNTRUSTED:
			rp.refuse(
				"microvm_tier_refused",
				"The microvm provider only runs Untrusted profiles.",
				provider=self.name,
				tier=request.isolation_tier,
				run_id=request.run_id,
			)
		if request.needs_broker:
			raise ProviderError("microvm cannot broker Frappe capabilities; profile must have none.")
		if request.workspace:
			raise ProviderError("microvm does not support persistent workspaces.")
		if request.network_policy:
			raise ProviderError("microvm cannot apply a Network Access Policy; clear it on the profile.")
		cfg = parse_config(request.provider_config)
		runtime = request.runtime or cfg.get("runtime") or dl._conf("huf_microvm_runtime", DEFAULT_RUNTIME)
		self.prepare(runtime)
		allowlist = dl._conf("huf_microvm_image_allowlist", []) or []
		image = dl.validate_image(
			request.image or cfg.get("template") or cfg.get("image"),
			allowlist,
			dl._conf("huf_microvm_default_image", dl.DEFAULT_IMAGE),
		)
		limits = dict(request.limits or {})
		if cfg.get("memory_mb"):
			limits["max_memory_mb"] = cfg["memory_mb"]
		if cfg.get("idle_timeout_s"):
			wall = dl._pos_int(limits.get("max_wall_time_s"), dl.DEFAULT_WALL_S)
			limits["max_wall_time_s"] = min(wall, cfg["idle_timeout_s"])
		argv = dl.build_argv(
			request.run_id,
			image,
			limits,
			runtime,
			self.command,
			self.docker_bin,
			allowed_runtimes=rp.KATA_RUNTIMES,
			cpus=cfg.get("cpu", 1),
		)
		return self._execute(argv, request, limits)

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Untrusted",
			network_isolation=True,
			filesystem_isolation=True,
			supports_broker=False,
			supports_cancel=True,
			runtimes=rp.KATA_RUNTIMES,
			notes="Untrusted only. Container under a Kata runtime (own guest kernel); needs /dev/kvm and a Kata runtime registered in Docker.",
		)
