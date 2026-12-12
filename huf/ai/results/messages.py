"""Fallback Tool Result message writer that routes raw results through the Result Store."""

import json

from huf.ai.results import policy as result_policy
from huf.ai.results.store import persist_result


def add_tool_result_message(
	conv_manager, conversation, run_name, tool_result, tool_name, tool_status,
	tool_call_name, call_id, agent_doc, provider, model, agent_name,
):
	"""Persist `tool_result` and add a bounded envelope/reference Tool Result message.

	Returns the new Agent Message name.
	"""
	result_doc, envelope = persist_result(
		result_content=tool_result,
		run=run_name,
		tool_call=tool_call_name,
		conversation=conversation.name,
		source_tool=tool_name,
		visibility="model_visible",
		agent_doc=agent_doc,
		status=tool_status,
	)
	use_reference = (result_doc.size_bytes or 0) > result_policy.INLINE_THRESHOLD_BYTES
	message = conv_manager.add_message(
		conversation,
		role="tool",
		content=json.dumps(envelope, default=str),
		provider=provider,
		model=model,
		agent=agent_name,
		run_name=run_name,
		kind="Tool Result",
		tool_call=tool_call_name,
		tool_call_id=call_id,
		record_kind="result_snapshot",
		context_policy="include_reference" if use_reference else "include_full",
		context_summary=result_doc.summary or envelope.get("summary", ""),
		reference_doctype="Agent Execution Result",
		reference_name=result_doc.name,
	)
	return message.name
