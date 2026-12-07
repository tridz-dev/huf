"""Bench command registration; also warms background workers.

``bench_helper`` imports ``<app>.commands`` in every bench process, including the parent of an RQ
worker. RQ forks a child per job, so importing the heavy agent stack here once means each forked job
starts warm instead of re-importing it (about 4 s and more on every queued Desk assistant turn).
Only worker processes preload; set ``huf_worker_preload: 0`` in common_site_config.json (or
env ``HUF_WORKER_PRELOAD=0``) to disable.
"""

import json
import os
import sys

commands = []


def _preload_wanted() -> bool:
	if os.environ.get("HUF_WORKER_PRELOAD") is not None:
		return os.environ["HUF_WORKER_PRELOAD"] != "0"
	for path in ("sites/common_site_config.json", "common_site_config.json"):
		try:
			with open(path) as handle:
				return json.load(handle).get("huf_worker_preload", 1) not in (0, "0", False)
		except (OSError, ValueError):
			continue
	return True


def _preload_agent_stack():
	import huf.ai.agent.integration
	import huf.ai.providers.litellm
	import huf.ai.run


if any(a in ("worker", "worker-pool") for a in sys.argv[1:4]) and _preload_wanted():
	try:
		_preload_agent_stack()
	except Exception:  # noqa: BLE001, S110 - preload is best effort; jobs import lazily as before
		pass
