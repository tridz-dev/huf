"""Drive the spike.

  python start.py <agent_id> "<message>"        start and wait for the result
  python start.py begin <agent_id> "<message>"  start, print the workflow id, do not wait
  python start.py signal <workflow_id> approve|deny
  python start.py cancel <workflow_id>
  python start.py result <workflow_id>          wait for the result of a started workflow
  python start.py history <workflow_id>         print the number of history events
"""

import asyncio
import os
import sys
import time
import uuid

from temporalio.client import Client

from worker import QUEUE
from workflow import HufAgentRun


async def main() -> None:
	client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
	cmd = sys.argv[1]
	if cmd == "signal":
		await client.get_workflow_handle(sys.argv[2]).signal(HufAgentRun.approval, sys.argv[3])
		return
	if cmd == "cancel":
		await client.get_workflow_handle(sys.argv[2]).cancel()
		return
	if cmd == "result":
		t0 = time.monotonic()
		try:
			print(await client.get_workflow_handle(sys.argv[2]).result(), f"({time.monotonic() - t0:.1f}s)")
		except Exception as exc:  # cancelled or failed workflows raise
			print("workflow ended:", type(exc).__name__, exc.__cause__ or "")
		return
	if cmd == "history":
		h = await client.get_workflow_handle(sys.argv[2]).fetch_history()
		print("history events:", len(h.events))
		return
	begin = cmd == "begin"
	agent_id, text = (sys.argv[2], sys.argv[3]) if begin else (sys.argv[1], sys.argv[2])
	wf_id = f"huf-run-{uuid.uuid4().hex[:8]}"
	print("workflow id:", wf_id, flush=True)
	if begin:
		await client.start_workflow(HufAgentRun.run, args=[agent_id, text], id=wf_id, task_queue=QUEUE)
		return
	t0 = time.monotonic()
	result = await client.execute_workflow(HufAgentRun.run, args=[agent_id, text], id=wf_id, task_queue=QUEUE)
	print(result, f"({time.monotonic() - t0:.1f}s)")


if __name__ == "__main__":
	asyncio.run(main())
