"""Existing RestrictedPython subprocess sandbox behind the provider interface.

Behaviour is unchanged: this only forwards to ``execution_sandbox.run_sandboxed``.
"""

from __future__ import annotations

from huf.ai.runtime.providers.base import Capabilities, SandboxProvider, SandboxRequest


class LocalPythonProvider(SandboxProvider):
	name = "local_python"

	def run(self, request: SandboxRequest):
		from huf.ai.tools.execution_sandbox import run_sandboxed

		handler = request.broker_handler
		return run_sandboxed(
			request.code,
			limits=request.limits,
			scratch_dir=request.scratch_dir,
			allowed_modules=request.allowed_modules,
			broker_handler=handler,
			broker_thread_start=getattr(handler, "thread_start", None),
			broker_thread_end=getattr(handler, "thread_end", None),
			inputs=request.inputs,
			capture_result=request.capture_result,
		)

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Restricted",
			network_isolation=False,
			filesystem_isolation=False,
			supports_broker=True,
			supports_cancel=False,
			notes="Same-host RestrictedPython subprocess.",
		)
