"""SSH provider descriptor.

SSH execution stays on its own tool path (``ssh_execution``, Trusted only); this
registers it in the provider registry so capabilities are discoverable. ``run``
refuses so nothing can accidentally route sandboxed code to a remote shell.
"""

from __future__ import annotations

from huf.ai.runtime.providers.base import (
	Capabilities,
	ProviderError,
	SandboxProvider,
	SandboxRequest,
)


class SSHProvider(SandboxProvider):
	name = "ssh"

	def run(self, request: SandboxRequest):
		raise ProviderError("The ssh provider is dispatched by the SSH execution tool, not by run_python.")

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Trusted",
			network_isolation=False,
			filesystem_isolation=False,
			supports_broker=False,
			supports_cancel=False,
			notes="Remote shell; Trusted only; unchanged ssh_execution path.",
		)
