"""Sandbox provider contract (T01-PR10). Frappe-free: pure types and the ABC."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class ProviderError(Exception):
	"""Provider could not be used (misconfigured, disabled, unavailable)."""


class ProviderUnavailable(ProviderError):
	"""The backing runtime (e.g. the Docker daemon) is not reachable."""


@dataclass
class SandboxRequest:
	"""One execution request. ``run_id`` keys cancel/cleanup (container label)."""

	run_id: str
	code: str
	limits: dict = field(default_factory=dict)
	allowed_modules: list = field(default_factory=list)
	scratch_dir: str | None = None
	inputs: dict | None = None
	capture_result: bool = False
	network_policy: str | None = None
	image: str | None = None
	runtime: str | None = None
	# Frappe-side callables for the local python broker; providers that cannot
	# broker (containers) must refuse when ``needs_broker`` is True.
	broker_handler: object | None = None
	needs_broker: bool = False
	# Remote providers (T01-PR11): name of the ``SSH Connection`` to run on.
	target: str | None = None
	# Provider-specific validated config (T01-PR15), e.g. E2B template / cost_limit.
	provider_config: dict | None = None
	# Persistent workspace mount (T01-PR13): {"volume": "huf-ws-<id>", "mode": "rw"|"ro"}.
	workspace: dict | None = None
	# Tier of the profile that asked for this run (Trusted / Restricted / Untrusted).
	isolation_tier: str | None = None


@dataclass(frozen=True)
class Capabilities:
	name: str
	max_tier: str
	network_isolation: bool
	filesystem_isolation: bool
	supports_broker: bool
	supports_cancel: bool
	runtimes: tuple = ()
	notes: str = ""

	def to_dict(self) -> dict:
		return {
			"name": self.name,
			"max_tier": self.max_tier,
			"network_isolation": self.network_isolation,
			"filesystem_isolation": self.filesystem_isolation,
			"supports_broker": self.supports_broker,
			"supports_cancel": self.supports_cancel,
			"runtimes": list(self.runtimes),
			"notes": self.notes,
		}


class SandboxProvider(ABC):
	name = ""

	def prepare(self) -> None:
		"""Validate the provider can run (raise ``ProviderError``). Default: ok."""

	@abstractmethod
	def run(self, request: SandboxRequest):
		"""Execute and return an ``ExecutionResult``-shaped object."""

	def cancel(self, run_id: str) -> bool:
		return False

	def cleanup(self, run_id: str) -> None:
		"""Release anything left for ``run_id``. Default: nothing."""

	@abstractmethod
	def describe_capabilities(self) -> Capabilities: ...
