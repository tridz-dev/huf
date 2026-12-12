"""``parallel`` node execution and the pure-step runner shared with parallel ``foreach``.

Moved out of ``huf.ai.flow.engine`` unchanged; ``engine`` re-exports these names. Engine internals are reached
through a function-level ``from huf.ai.flow import engine`` (late lookup, so patches on ``engine`` still apply).
"""


def _pure_node_runner(settings):
	"""``run_node(node, branch_context)`` for the parallel executors: one allow-listed step over a private context.

	Only :data:`parallel_safety.THREAD_SAFE_TYPES` are reachable; the run context is rebuilt around the branch's own
	:class:`GraphContext`, and no ``flow_run`` is passed, so a step that reached for the run document would fail
	closed instead of touching shared state from a worker thread.
	"""
	from huf.ai.flow import engine

	run_ctx = engine._run_context(settings)
	base = dict(settings or {})
	version = run_ctx.version if run_ctx is not None else None

	def run_node(node, branch_ctx: engine.GraphContext) -> dict:
		executor = engine._PURE_EXECUTORS.get(node.get("type"))
		if executor is None or node.get("type") not in engine.parallel_safety.THREAD_SAFE_TYPES:
			return {"status": "failed", "error": "This step cannot run inside a parallel branch."}
		if engine.is_turned_off(node):
			return engine.turned_off_result()
		branch_settings = engine.FlowRunContext(base, flow_run=None, version=version, context=branch_ctx)
		try:
			return executor(None, node, node.get("config") or {}, branch_settings)
		except engine.TemplateError as exc:
			return {"status": "failed", "error": engine.plain_error(str(exc))}

	return run_node


def _exec_parallel(flow_run, node: dict, config: dict, settings: dict):
	"""Execute a ``parallel`` node: its branches run at once on worker threads (``Agent Settings.flow_parallel_enabled``)."""
	from huf.ai.flow import engine

	run_ctx = engine._run_context(settings)
	limits = ((run_ctx.definition.get("contract") or {}).get("limits") or {}) if run_ctx is not None else {}
	return engine.parallel_exec.exec_parallel(
		flow_run,
		node,
		config,
		engine._context_of(flow_run, settings),
		by_id=engine._flow_nodes_by_id(settings),
		run_node=engine._pure_node_runner(settings),
		is_cancelled=lambda: engine.run_cancelled(flow_run.name),
		enabled=engine.parallel_safety.parallel_enabled,
		limits=limits,
	)
