"""Run a worker: HUF_API_KEY=... python worker.py (needs `temporal server start-dev`)."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

import activities
from workflow import HufAgentRun

QUEUE = "huf-spike"


async def main() -> None:
	client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
	with ThreadPoolExecutor(max_workers=8) as pool:
		worker = Worker(
			client,
			task_queue=QUEUE,
			workflows=[HufAgentRun],
			activities=[
				activities.start_run,
				activities.poll_run,
				activities.pending_approvals,
				activities.resume_run,
				activities.cancel_run,
			],
			activity_executor=pool,
		)
		await worker.run()


if __name__ == "__main__":
	asyncio.run(main())
