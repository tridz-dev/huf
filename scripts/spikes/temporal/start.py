"""Start a run: python start.py <agent_id> "<message>" ; then optionally
python start.py signal <workflow_id> approve|deny"""

import asyncio
import os
import sys
import uuid

from temporalio.client import Client

from worker import QUEUE
from workflow import HufAgentRun


async def main() -> None:
	client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
	if sys.argv[1] == "signal":
		await client.get_workflow_handle(sys.argv[2]).signal(HufAgentRun.approval, sys.argv[3])
		return
	wf_id = f"huf-run-{uuid.uuid4().hex[:8]}"
	print("workflow id:", wf_id)
	result = await client.execute_workflow(
		HufAgentRun.run, args=[sys.argv[1], sys.argv[2]], id=wf_id, task_queue=QUEUE
	)
	print(result)


if __name__ == "__main__":
	asyncio.run(main())
