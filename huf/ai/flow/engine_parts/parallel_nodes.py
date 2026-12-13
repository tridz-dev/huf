"""``parallel`` node execution and the pure-step runner shared with parallel ``foreach``.

Moved out of ``huf.ai.flow.engine`` unchanged; ``engine`` re-exports these names. Engine internals are reached
through a function-level ``from huf.ai.flow import engine`` (late lookup, so patches on ``engine`` still apply).
"""


def _pure_node_runner(settings, flow_run=None, worker_steps: bool = False):
	"""``run_node(node, branch_context)`` for the parallel executors: one allow-listed step over a private context.

	Only :data:`parallel_safety.THREAD_SAFE_TYPES` are reachable; the run context is rebuilt around the branch's own
	:class:`GraphContext`, and no ``flow_run`` is passed, so a step that reached for the run document would fail
	closed instead of touching shared state from a worker thread.

	With ``worker_steps`` (``Agent Settings.flow_parallel_worker_steps_enabled``, read by the caller on the
	orchestrating thread) a step in :data:`parallel_safety.WORKER_STEP_TYPES` runs its normal executor on the worker
	thread through :class:`FlowWorkerContext`: own database connection, committed or rolled back per step, the run's
	budget and test scope carried over, and a flow-run proxy that records writes instead of making them.
	"""
	from huf.ai.flow import engine

	run_ctx = engine._run_context(settings)
	base = dict(settings or {})
	version = run_ctx.version if run_ctx is not None else None
	worker = None
	if worker_steps:
		from huf.ai.flow.parallel.worker_context import FlowWorkerContext

		worker = FlowWorkerContext(flow_run)  # captured here, on the orchestrating thread

	def run_node(node, branch_ctx: engine.GraphContext) -> dict:
		ntype = node.get("type")
		on_worker = worker is not None and ntype in engine.parallel_safety.WORKER_STEP_TYPES
		if not on_worker and (
			engine._PURE_EXECUTORS.get(ntype) is None or ntype not in engine.parallel_safety.THREAD_SAFE_TYPES
		):
			return {"status": "failed", "error": "This step cannot run inside a parallel branch."}
		if engine.is_turned_off(node):
			return engine.turned_off_result()
		if on_worker:
			return _run_worker_step(engine, worker, node, base, version, branch_ctx)
		executor = engine._PURE_EXECUTORS[ntype]
		branch_settings = engine.FlowRunContext(base, flow_run=None, version=version, context=branch_ctx)
		try:
			return executor(None, node, node.get("config") or {}, branch_settings)
		except engine.TemplateError as exc:
			return {"status": "failed", "error": engine.plain_error(str(exc))}

	return run_node


def _run_worker_step(engine, worker, node: dict, base: dict, version, branch_ctx) -> dict:
	"""One database / tool / agent step on this (worker) thread, in its own connection and with a proxied flow run."""
	executor = engine._NODE_EXECUTORS.get(node.get("type"))
	if executor is None:
		return {"status": "failed", "error": "This step cannot run inside a parallel branch."}
	proxy = worker.proxy()

	def call() -> dict:
		branch_settings = engine.FlowRunContext(base, flow_run=proxy, version=version, context=branch_ctx)
		if engine.test_gate.is_test_run(proxy):  # same simulation as _execute_node: a test run never writes or sends
			simulated = engine.test_gate.simulate_node(node, branch_ctx.resolve)
			if simulated is not None:
				return simulated
		try:
			return executor(proxy, node, node.get("config") or {}, branch_settings)
		except engine.TemplateError as exc:
			return {"status": "failed", "error": engine.plain_error(str(exc))}

	return worker.call(call)


def _exec_parallel(flow_run, node: dict, config: dict, settings: dict):
	"""Execute a ``parallel`` node: its branches run at once on worker threads (``Agent Settings.flow_parallel_enabled``)."""
	from huf.ai.flow import engine

	run_ctx = engine._run_context(settings)
	limits = ((run_ctx.definition.get("contract") or {}).get("limits") or {}) if run_ctx is not None else {}
	worker_steps = engine.parallel_safety.worker_steps_enabled()
	return engine.parallel_exec.exec_parallel(
		flow_run,
		node,
		config,
		engine._context_of(flow_run, settings),
		by_id=engine._flow_nodes_by_id(settings),
		run_node=engine._pure_node_runner(settings, flow_run, worker_steps),
		is_cancelled=lambda: engine.run_cancelled(flow_run.name),
		enabled=engine.parallel_safety.parallel_enabled,
		limits=limits,
		worker_steps=worker_steps,
	)
