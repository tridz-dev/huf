"""Reference HUF Runner process: register, heartbeat, claim, run the loop, complete.

Config is env-only (flags override): HUF_URL, HUF_RUNNER_TOKEN, HUF_RUNNER_CONCURRENCY,
HUF_RUNNER_STREAM, HUF_RUNNER_RAW_KEY_LEASE (discouraged), HUF_RUNNER_MODEL_PREFIX and
HUF_RUNNER_API_BASE (both only used with the raw key lease). Stateless: a crash is recovered by HUF through
lease expiry and requeue. Stdlib + litellm only; never imports ``frappe``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import __version__
from .client import ApiError, AuthError, HufClient, LeaseFenced
from .loop import JobContext, RunLoop

log = logging.getLogger("huf_runner")
HEARTBEAT_S = 15.0
CLAIM_WAIT_S = 10


class Runner:
	def __init__(
		self,
		client: HufClient,
		*,
		concurrency: int = 1,
		llm=None,
		raw_key_lease: bool = False,
		stream: bool = False,
		model_prefix="",
		api_base=None,
		heartbeat_s: float = HEARTBEAT_S,
		claim_wait_s: int = CLAIM_WAIT_S,
		loop_kwargs: dict | None = None,
		executor=None,
	):
		self.executor = executor  # optional headless ops executor (T01-PR12)
		self.client, self.concurrency, self.llm = client, max(1, concurrency), llm
		self.raw_key_lease, self.stream_model = raw_key_lease, stream
		self.model_prefix, self.api_base = model_prefix, api_base
		self.heartbeat_s, self.claim_wait_s = heartbeat_s, claim_wait_s
		self.loop_kwargs = loop_kwargs or {}
		self.stop = threading.Event()
		self._active = 0
		self._lock = threading.Lock()
		self.results: list = []

	def capabilities(self) -> dict:
		caps = {"max_concurrency": self.concurrency}
		if self.executor is not None:
			caps.update(self.executor.capabilities())
		return caps

	# -- lifecycle --------------------------------------------------------
	def start(self) -> None:
		info = self.client.register(self.capabilities(), __version__)
		for w in info.get("warnings") or []:
			log.warning("capability warning: %s", w)
		threading.Thread(target=self._heartbeats, daemon=True, name="heartbeat").start()

	def _heartbeats(self) -> None:
		while not self.stop.wait(self.heartbeat_s):
			try:
				self.client.heartbeat()
			except AuthError:
				log.error("runner token rejected; shutting down")
				self.stop.set()
			except Exception as exc:  # noqa: BLE001
				log.warning("heartbeat failed: %s", exc)

	def serve(self, max_jobs_total: int | None = None) -> None:
		"""Claim loop. ``max_jobs_total`` bounds the run (tests); None = until stopped."""
		self.start()
		done = 0
		with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
			while not self.stop.is_set() and (max_jobs_total is None or done < max_jobs_total):
				free = self.concurrency - self._active
				if free <= 0:
					self.stop.wait(0.2)
					continue
				try:
					jobs = self.client.claim_job(free, self.claim_wait_s).get("jobs") or []
				except AuthError:
					log.error("runner token rejected; shutting down")
					break
				except Exception as exc:  # noqa: BLE001
					log.warning("claim failed: %s", exc)
					self.stop.wait(2.0)
					continue
				for job in jobs:
					with self._lock:
						self._active += 1
					pool.submit(self._run_job, job)
					done += 1
				if not jobs:
					self.stop.wait(0.2 if self.claim_wait_s else 1.0)
			# leaving the with-block waits for in-flight jobs (graceful stop)

	# -- one job ----------------------------------------------------------
	def _run_job(self, job: dict) -> None:
		ctx = JobContext(job)
		done = threading.Event()
		lease = threading.Thread(target=self._lease_loop, args=(ctx, job, done), daemon=True)
		lease.start()
		try:
			res = RunLoop(
				self.client,
				ctx,
				llm=self.llm,
				raw_key_lease=self.raw_key_lease,
				stream=self.stream_model,
				model_prefix=self.model_prefix,
				api_base=self.api_base,
				**self.loop_kwargs,
			).run()
			self.results.append((ctx.run_id, res))
			log.info("run %s finished: %s", ctx.run_id, res.get("status"))
		except LeaseFenced:
			log.warning("run %s: lease lost, abandoning (HUF requeues)", ctx.run_id)
		except Exception:
			log.exception("run %s crashed; lease will expire", ctx.run_id)
		finally:
			done.set()
			with self._lock:
				self._active -= 1

	def _lease_loop(self, ctx: JobContext, job: dict, done: threading.Event) -> None:
		ttl = max(float(job.get("lease_expires_at", 0)) - time.time(), 3.0)
		interval = max(ttl / 3.0, 1.0)
		while not done.wait(interval):
			try:
				r = self.client.renew_lease(ctx.run_id, ctx.token)
				ctx.token = r["lease_token"]
				if r.get("cancel_requested"):
					ctx.cancel.set()
				interval = max((float(r.get("lease_expires_at", 0)) - time.time()) / 3.0, 1.0)
			except LeaseFenced:
				ctx.fenced.set()
				return
			except ApiError as exc:
				log.warning("renew failed: %s", exc)
			except Exception as exc:  # noqa: BLE001
				log.warning("renew error: %s", exc)


def _env_flag(name: str) -> bool:
	return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def parse_args(argv=None):
	p = argparse.ArgumentParser(prog="huf_runner", description="Reference HUF Runner")
	p.add_argument("--url", default=os.environ.get("HUF_URL"), help="HUF site base URL (env HUF_URL)")
	p.add_argument("--concurrency", type=int, default=int(os.environ.get("HUF_RUNNER_CONCURRENCY", "1")))
	p.add_argument(
		"--model-prefix",
		default=os.environ.get("HUF_RUNNER_MODEL_PREFIX", ""),
		help="raw key lease only: prepended to the manifest model for litellm, e.g. 'openai/'",
	)
	p.add_argument("--api-base", default=os.environ.get("HUF_RUNNER_API_BASE"), help="raw key lease only")
	p.add_argument(
		"--stream",
		action="store_true",
		default=_env_flag("HUF_RUNNER_STREAM"),
		help="use the streaming model proxy endpoint (model_stream)",
	)
	p.add_argument(
		"--raw-key-lease",
		action="store_true",
		default=_env_flag("HUF_RUNNER_RAW_KEY_LEASE"),
		help="DISCOURAGED: lease the raw provider key and call the provider directly instead of the model proxy",
	)
	p.add_argument(
		"--executor",
		choices=["headless"],
		default=None,
		help="also act as a headless executor: advertise and serve workspace ops (needs --workspace)",
	)
	p.add_argument(
		"--workspace", default=os.environ.get("HUF_RUNNER_WORKSPACE"), help="confined workspace root"
	)
	p.add_argument(
		"--mcp-config", default=None, help="JSON file {name: {command, args}} of allowed MCP servers"
	)
	p.add_argument("--insecure-dev", action="store_true", help="allow plain http (local development only)")
	p.add_argument("-v", "--verbose", action="store_true")
	return p.parse_args(argv)


def main(argv=None) -> int:
	args = parse_args(argv)
	token = os.environ.get("HUF_RUNNER_TOKEN", "")  # env only: never on the command line
	logging.basicConfig(
		level=logging.DEBUG if args.verbose else logging.INFO,
		format="%(asctime)s %(levelname)s %(name)s %(message)s",
	)
	if not args.url or not token:
		print("HUF_URL (or --url) and HUF_RUNNER_TOKEN are required", file=sys.stderr)
		return 2
	try:
		client = HufClient(args.url, token, insecure_dev=args.insecure_dev)
	except ValueError as exc:
		print(f"error: {exc}", file=sys.stderr)
		return 2
	executor = None
	if args.executor == "headless":
		if not args.workspace:
			print("--executor headless requires --workspace (or HUF_RUNNER_WORKSPACE)", file=sys.stderr)
			return 2
		from .ops import Executor

		try:
			servers = json.load(open(args.mcp_config)) if args.mcp_config else {}
			executor = Executor(args.workspace, mcp_servers=servers)
		except (ValueError, OSError) as exc:
			print(f"error: {exc}", file=sys.stderr)
			return 2
	runner = Runner(
		client,
		concurrency=args.concurrency,
		raw_key_lease=args.raw_key_lease,
		stream=args.stream,
		model_prefix=args.model_prefix,
		api_base=args.api_base,
		executor=executor,
	)
	for sig in (signal.SIGINT, signal.SIGTERM):
		signal.signal(sig, lambda *_: runner.stop.set())
	runner.serve()
	return 0


if __name__ == "__main__":
	sys.exit(main())
