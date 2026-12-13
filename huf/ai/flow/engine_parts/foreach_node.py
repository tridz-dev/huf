"""``foreach`` node execution: walk the body chain once per item.

Moved out of ``huf.ai.flow.engine`` unchanged; ``engine`` re-exports these names. Engine internals are reached
through a function-level ``from huf.ai.flow import engine`` (late lookup, so patches on ``engine`` still apply).
"""


def _run_sub_chain(flow_run, settings: dict, node_ids: list) -> dict:
	"""Walk one self-contained chain of node ids (a ``foreach`` body) to completion, re-using :func:`_execute_node`'s own
	dispatch table so every node type -- including a nested ``condition`` --
	behaves exactly as it would on the main chain. Bounded by the chain's own
	length (+2 headroom, mirroring ``procedure_runtime._sub_executor``): this
	is a distinct budget from the run's ``max_hops``, never charged against it.

	Records each visited node's output into the shared ``GraphContext`` (the
	same ``node_id -> output`` bookkeeping ``GraphExecutor.run`` does for the
	main chain, executor.py:744) so a ``foreach.config.collect`` reference
	into a body node's output -- or any ``{"$from": "<node_id>...."}`` inside
	the chain itself -- resolves, instead of silently returning ``None``.
	"""
	from huf.ai.flow import engine

	ctx = engine._context_of(flow_run, settings)
	by_id = engine._flow_nodes_by_id(settings)
	cursor = node_ids[0] if node_ids else None
	max_hops = len(node_ids) + 2
	hops = 0
	last_result = {"status": "success"}

	while cursor is not None:
		hops += 1
		if hops > max_hops:
			return {
				"status": "failed",
				"error": "The steps inside this loop kept going without ending. Check how they are connected.",
			}

		node = by_id.get(cursor)
		if node is None:
			return {
				"status": "failed",
				"error": "A step inside this loop points at a step that no longer exists. Reconnect it.",
			}
		if node.get("type") == "human.approval":
			return {
				"status": "failed",
				"error": f"{engine.step_ref(node, True)} waits for approval, which a loop cannot do. Move it outside the loop.",
			}
		if node.get("type") == "wait":
			return {
				"status": "failed",
				"error": f"{engine.step_ref(node, True)} is a wait step. Wait steps cannot be used inside a loop. Move it outside the loop.",
			}
		if engine.retry_policy_of(node):
			return {
				"status": "failed",
				"error": f"{engine.step_ref(node, True)} is set to try again if it fails, which a loop cannot do. Remove the retry setting or move the step outside the loop.",
			}
		if node.get("type") == "code.run":
			return {
				"status": "failed",
				"error": f"{engine.step_ref(node, True)} runs code, which a loop cannot do. Move it outside the loop.",
			}

		last_result = engine._execute_node(flow_run, node, settings)
		ctx.record_output(cursor, last_result.get("output", last_result.get("result")))
		if last_result.get("status") == "failed":
			on_error = node.get("on_error")
			if not on_error:
				return last_result
			cursor = on_error
			continue

		if (
			engine.node_registry.routing_for(node.get("type"), engine.NODE_ROUTING)
			== engine.RoutingMode.SELF_ROUTED
		):
			cursor = last_result.get("next_node_id")
		else:
			cursor = node.get("next")

	return last_result


def _exec_foreach(flow_run, node: dict, config: dict, settings: dict) -> dict:
	"""
	Execute foreach node: run ``config.body`` once per element of ``config.items``
	(graph_ir.schema.json ``ForeachNode``).

	Config: ``items`` (reference to a list), ``body`` (node ids, chain order), ``max_iterations``,
	``on_item_error`` (``fail`` stops the loop and fails the node; ``skip`` drops that item and
	carries on), ``collect`` (reference evaluated after each successful item; the results form the
	node's output list), ``item_var`` / ``index_var`` (names the current item / index are also bound
	to in the run input while the body runs; ``foreach.item`` / ``foreach.index`` always work).
	The done edge is the node's own ``next``, taken by the router once this node succeeds.

	The body is a self-contained chain walked by :func:`_run_sub_chain`, never re-entering the main
	chain, and the iteration cap is its own budget, never the run's ``max_hops`` (spec/graph-ir.md
	section 2.1).
	"""
	from huf.ai.flow import engine

	ctx = engine._context_of(flow_run, settings)
	items = ctx.resolve(config.get("items"))
	if not isinstance(items, list):
		return {
			"status": "failed",
			"error": f"{engine.step_ref(node, True)} needs a list to go through, but got something else. Choose a list from an earlier step.",
		}

	run_ctx = engine._run_context(settings)
	contract_limits = (
		((run_ctx.definition.get("contract") or {}).get("limits") or {}) if run_ctx is not None else {}
	)
	caps = [
		c
		for c in (config.get("max_iterations"), contract_limits.get("max_foreach_iterations"))
		if c is not None
	]
	effective_cap = min(caps) if caps else len(items)
	if len(items) > effective_cap:
		return {
			"status": "failed",
			"error": f"{engine.step_ref(node, True)} got {len(items)} items, but its limit is {effective_cap}. Raise the limit or send fewer items.",
		}

	if config.get("mode") == engine.parallel_safety.FOREACH_MODE_PARALLEL:
		# Worker threads run only allow-listed steps; every DB access stays on this thread (see flow/parallel).
		worker_steps = engine.parallel_safety.worker_steps_enabled()
		return engine.parallel_exec.exec_parallel_foreach(
			flow_run,
			node,
			config,
			ctx,
			items,
			by_id=engine._flow_nodes_by_id(settings),
			run_node=engine._pure_node_runner(settings, flow_run, worker_steps),
			is_cancelled=lambda: engine.run_cancelled(flow_run.name),
			enabled=engine.parallel_safety.parallel_enabled,
			worker_steps=worker_steps,
		)

	body_ids = config.get("body") or []
	collect_ref = config.get("collect")
	on_item_error = config.get("on_item_error", "fail")
	item_var = config.get("item_var") or "item"
	index_var = config.get("index_var") or "index"

	_MISSING = object()
	saved = {k: ctx.data.get(k, _MISSING) for k in (item_var, index_var)}

	results = []
	skipped = []
	outer_vars = ctx.loop_vars
	ctx.loop_vars = outer_vars | {item_var, index_var}
	try:
		for index, item in enumerate(items):
			ctx.push_foreach(item, index)
			ctx.data[item_var] = item
			ctx.data[index_var] = index
			try:
				outcome = engine._run_sub_chain(flow_run, settings, body_ids)
				if outcome.get("status") != "success":
					if on_item_error == "skip":
						skipped.append({"index": index, "error": outcome.get("error")})
						continue
					return {
						"status": "failed",
						"error": f'{engine.step_ref(node, True)} stopped at item {index + 1}: {outcome.get("error")}',
					}
				results.append(ctx.resolve(collect_ref) if collect_ref is not None else None)
			finally:
				ctx.pop_foreach()
	finally:
		ctx.loop_vars = outer_vars
		for key, value in saved.items():
			if value is _MISSING:
				ctx.data.pop(key, None)
			else:
				ctx.data[key] = value

	engine._persist_context(flow_run, ctx, settings)
	return {"status": "success", "result": results, "output": results, "skipped": skipped}
