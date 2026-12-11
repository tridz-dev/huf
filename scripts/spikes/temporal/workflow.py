"""Workflow: start one HUF agent run, wait for it, relay approval signals, support cancel.

Deterministic by construction: no clock, random or network use here; all of that is in activities.
The v1 run status never becomes `requires_action`; a pending approval is seen as an `approval.required` event.
"""

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
	import activities as acts

TERMINAL = {"completed", "failed", "cancelled"}
SHORT = dict(start_to_close_timeout=timedelta(seconds=45), retry_policy=RetryPolicy(maximum_attempts=5))
# POST /responses is not idempotent server-side: never retry it blindly.
START = dict(start_to_close_timeout=timedelta(seconds=45), retry_policy=RetryPolicy(maximum_attempts=1))
POLL_SECONDS = 2


@workflow.defn
class HufAgentRun:
	def __init__(self) -> None:
		self._decision: str | None = None

	@workflow.signal
	def approval(self, decision: str) -> None:
		"""decision is 'approve' or 'deny'."""
		self._decision = decision

	@workflow.run
	async def run(self, agent_id: str, input_text: str) -> dict:
		wf_id = workflow.info().workflow_id
		run_id = await workflow.execute_activity(acts.start_run, args=[agent_id, input_text, wf_id], **START)
		try:
			while True:
				state = await workflow.execute_activity(acts.poll_run, run_id, **SHORT)
				if state["status"] in TERMINAL:
					return {"run_id": run_id, **state}
				pending = await workflow.execute_activity(acts.pending_approvals, run_id, **SHORT)
				if pending and self._decision:
					await workflow.execute_activity(
						acts.resume_run, args=[run_id, self._decision, pending[0]], **SHORT
					)
					self._decision = None
				await asyncio.sleep(POLL_SECONDS)
		except asyncio.CancelledError:
			# Cancelling the workflow cancels the HUF run too; run it detached from cancellation.
			await asyncio.shield(workflow.execute_activity(acts.cancel_run, run_id, **SHORT))
			raise
