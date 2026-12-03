# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Evaluation / test-run gate applied before an MCP tool call (split out of mcp_client)."""

from huf.ai.flow.testrun.gate import agent_tool_gate


def gate_mcp_call(server_name: str, tool_name: str, args: dict, ctx):
	"""Return a held/simulated result when evaluation or a test run must not call the MCP tool, else None."""
	from huf.ai.evals.sandbox import eval_applies, gate_tool_call

	run_ctx = ctx if isinstance(ctx, dict) else (getattr(ctx, "context", None) or {})
	# evaluation: MCP tools are external unless allow-listed read-only
	held = gate_tool_call(f"mcp__{server_name}__{tool_name}", args, run_ctx, "MCP")
	if held is not None:
		return held
	if not eval_applies(run_ctx.get("agent_run_id")):
		return agent_tool_gate(tool_name, args, ctx)  # a test run never calls an MCP tool that could send or change something
	return None
