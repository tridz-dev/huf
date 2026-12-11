"""Provider registry: name -> provider instance (T01-PR10)."""

from __future__ import annotations

from huf.ai.runtime.providers.base import ProviderError, SandboxProvider

DEFAULT_PROVIDER = "local_python"


def _factories() -> dict:
	from huf.ai.runtime.providers.docker_local import DockerLocalProvider
	from huf.ai.runtime.providers.docker_remote import DockerRemoteProvider
	from huf.ai.runtime.providers.e2b import E2BProvider
	from huf.ai.runtime.providers.local_python import LocalPythonProvider
	from huf.ai.runtime.providers.microvm import MicroVMProvider
	from huf.ai.runtime.providers.ssh import SSHProvider

	return {
		"local_python": LocalPythonProvider,
		"ssh": SSHProvider,
		"docker_local": DockerLocalProvider,
		"docker_remote": DockerRemoteProvider,
		"e2b": E2BProvider,
		"microvm": MicroVMProvider,
	}


def get_provider(name: str | None) -> SandboxProvider:
	name = name or DEFAULT_PROVIDER
	factory = _factories().get(name)
	if factory is None:
		raise ProviderError(f"Unknown or unimplemented sandbox provider: {name!r}")
	return factory()


def list_providers() -> dict:
	"""``{name: capabilities dict}`` for every implemented provider."""
	return {n: f().describe_capabilities().to_dict() for n, f in _factories().items()}
