"""Workflow: start one HUF agent run, wait for it, accept an approval signal, support cancel.

Deterministic by construction: no clock, random or network use here; all of that is in activities.
"""

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
	import activities as acts

TERMINAL = {"completed", "failed", "cancelled"}
SHORT = dict(start_to_close_timeout=timedelta(seconds=45), retry_policy=RetryPolicy(maximum_attempts=5))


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
		run_id = await workflow.execute_activity(acts.start_run, args=[agent_id, input_text, wf_id], **SHORT)
		try:
			while True:
				state = await workflow.execute_activity(acts.poll_run, run_id, **SHORT)
				if state["status"] in TERMINAL:
					return {"run_id": run_id, **state}
				if state["status"] == "requires_action" or self._decision:
					# Wait for the human decision delivered as a signal, then relay it.
					await workflow.wait_condition(lambda: self._decision is not None)
					await workflow.execute_activity(acts.resume_run, args=[run_id, self._decision], **SHORT)
					self._decision = None
				await asyncio.sleep(3)
		except asyncio.CancelledError:
			# Cancelling the workflow cancels the HUF run too; run it detached from cancellation.
			await asyncio.shield(workflow.execute_activity(acts.cancel_run, run_id, **SHORT))
			raise
