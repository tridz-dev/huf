"""Run-context injection into tool args (and the harness marker that tracks it)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from huf.ai.tools.invocation import RunContext


INJECTED_KEYS_MARKER = "_huf_injected_keys"

# Function-path prefixes whose tools always get conversation/run/agent from the server-side run
# context (the model's values are overwritten). Apps add their own with the
# ``huf_pinned_tool_prefixes`` hook (a list of dotted prefixes, e.g. "myapp.ai_tools.").
# The tools that start another agent are here because the key restriction is read from the calling run.
_BUILTIN_PINNED_PREFIXES = (
	"huf.ai.deskai.tools.",
	"huf.ai.sdk_tools.handle_run_agent",
	"huf.ai.handlers.agent_runner.",
	"huf.ai.tools.hub.delegate.",
)


def pinned_tool_prefixes() -> tuple[str, ...]:
	try:
		import frappe

		extra = frappe.get_hooks("huf_pinned_tool_prefixes") or []
	except Exception:  # no site loaded (unit tests, scripts)
		extra = []
	return _BUILTIN_PINNED_PREFIXES + tuple(p for p in extra if isinstance(p, str) and p.strip())


def is_pinned_tool_path(function_path: str | None) -> bool:
	"""True when the tool's handler must receive run identity from the server, never the model."""
	return bool(function_path) and str(function_path).startswith(pinned_tool_prefixes())


PINNED_RUN_KEYS = ("conversation_id", "agent_run_id", "agent_name")


def pin_run_identity(args_dict: dict, ctx) -> dict:
	"""Server-pinned tools: the run context's ids always replace whatever the caller (the model) passed. A run without one
	(no conversation, a flow or scheduled run) gets None, so a model-supplied id never gets through."""
	for key in PINNED_RUN_KEYS:
		args_dict[key] = getattr(ctx, key, None) or None
	return args_dict


def drop_injected_marker(args_dict: dict, handler) -> dict:
	"""Remove the harness marker from args unless the handler is a CRUD handler.

	Only ``huf.ai.handlers.crud`` reads the marker; every other **kwargs handler
	(telegram validation, idempotency keys, local MCP forwarding) must never see it.
	"""
	import inspect

	try:
		target = inspect.unwrap(handler)  # follow functools.wraps chains
	except ValueError:
		target = handler
	if INJECTED_KEYS_MARKER in args_dict and getattr(target, "__module__", "") != "huf.ai.handlers.crud":
		args_dict = {k: v for k, v in args_dict.items() if k != INJECTED_KEYS_MARKER}
	return args_dict


def _merge_run_context(args_dict: dict, ctx: "RunContext") -> dict:
	"""Inject run-context values into tool args without clobbering the
	caller's own. Ported byte-for-byte from ``sdk_tools._merge_run_context``
	including the blank-string-counts-as-absent semantics documented there
	(a real production incident, not incidental -- see the seam audit's
	"must be preserved byte-for-byte" list).
	"""
	huf_ctx = {
		"conversation_id": ctx.conversation_id,
		"agent_run_id": ctx.agent_run_id,
		"agent_name": ctx.agent_name,
	}
	# The model must never supply the marker: always discard its value.
	args_dict.pop(INJECTED_KEYS_MARKER, None)
	injected = []
	for key, value in huf_ctx.items():
		if value is None:
			continue
		current = args_dict.get(key)
		if current is None or (isinstance(current, str) and not current.strip()):
			args_dict[key] = value
			injected.append(key)

	if ctx.call_id:
		# Overwrite, as sdk_tools does: the model must not choose the id.
		args_dict["call_id"] = ctx.call_id
		injected.append("call_id")

	if injected:
		# Lets handlers tell harness-injected keys from model-supplied ones.
		args_dict["_huf_injected_keys"] = injected

	return args_dict
