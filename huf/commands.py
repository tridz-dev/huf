"""Bench command registration; also warms background workers.

``bench_helper`` imports ``<app>.commands`` in every bench process, including the parent of an RQ
worker. RQ forks a child per job, so importing the heavy agent stack here once means each forked job
starts warm instead of re-importing it (about 4 s and more on every queued Desk assistant turn).
Only worker processes preload; set ``huf_worker_preload: 0`` in common_site_config.json (or
env ``HUF_WORKER_PRELOAD=0``) to disable.

Note: preloaded code is frozen in the worker parent, so Huf code changes need a worker restart to
take effect.
"""

import json
import logging
import os
import sys
import threading

commands = []
logger = logging.getLogger("huf.preload")
WORKER_COMMANDS = ("worker", "worker-pool")


def _config_path() -> str:
	from frappe.utils import get_bench_path

	return os.path.join(get_bench_path(), "sites", "common_site_config.json")


def _preload_wanted() -> bool:
	if os.environ.get("HUF_WORKER_PRELOAD") is not None:
		return os.environ["HUF_WORKER_PRELOAD"] != "0"
	try:
		with open(_config_path()) as handle:
			return json.load(handle).get("huf_worker_preload", 1) not in (0, "0", False)
	except (OSError, ValueError, ImportError):
		return True


def _is_worker_invocation(argv) -> bool:
	"""``bench worker`` runs ``bench_helper frappe worker ...``: the command is argv[2]."""
	return len(argv) > 2 and argv[2] in WORKER_COMMANDS


def _preload_agent_stack():
	import huf.ai.agent.integration
	import huf.ai.providers.litellm
	import huf.ai.run


def _warn_if_threads_started(before: int):
	"""RQ forks per job; a background thread started by preload does not exist in the child."""
	after = threading.active_count()
	if after > before:
		names = ", ".join(t.name for t in threading.enumerate() if t is not threading.main_thread())
		logger.warning(
			"huf preload started %d background thread(s) (%s); forked jobs will not have them",
			after - before,
			names,
		)


if _is_worker_invocation(sys.argv) and _preload_wanted():
	# Keep litellm from starting its own telemetry threads before fork.
	os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
	_threads_before = threading.active_count()
	try:
		_preload_agent_stack()
	except Exception:  # noqa: BLE001 - preload is best effort; jobs import lazily as before
		logger.warning("huf worker preload failed; jobs will import lazily", exc_info=True)
	else:
		_warn_if_threads_started(_threads_before)
