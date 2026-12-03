"""Eval-mode isolation: nothing an evaluation runs may send, write or call out for real.

``eval_mode`` is a context variable (mirrored on ``frappe.flags.huf_eval``) that is set only through the
:func:`eval_mode` context manager and cleared in ``finally``. Every tool execution path asks
:func:`gate_tool_call` (SDK tools, MCP tools and the deterministic ``invoke_tool`` path all reach it through
``flow/testrun/gate.py``); calls whose side effect is ``write`` or ``external`` are recorded and answered with a
mock instead of running.

Fail closed: the contextvar does not cross a process boundary, so a child job must be handed the payload from
:func:`context_payload` explicitly. A job that lost it is still caught because its Agent Run carries
``run_kind = "eval"`` (:func:`agent_run_is_eval`), and a lookup that fails counts as eval.
"""

from __future__ import annotations

import contextvars
import json
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import frappe

EVAL_RUN_KIND = "eval"
FLAG = "huf_eval"

NONE, READ, WRITE, EXTERNAL = "none", "read", "write", "external"
SIDE_EFFECTS = (NONE, READ, WRITE, EXTERNAL)
DEFAULT_SIDE_EFFECT = WRITE  # unknown / unclassified tools are default-deny
SAFE = (NONE, READ)

_EFFECT_TO_SIDE_EFFECT = {"reads": READ, "changes": WRITE, "sends": EXTERNAL}

MAX_INTERCEPTED = 500


@dataclass
class EvalContext:
	"""State of one evaluation scope. ``intercepted`` collects what the sandbox held back."""

	evaluation_run: str | None = None
	allow_live_tools: frozenset = frozenset()
	tool_mocks: dict = field(default_factory=dict)
	read_only_mcp: frozenset = frozenset()
	intercepted: list = field(default_factory=list)


_current: contextvars.ContextVar[EvalContext | None] = contextvars.ContextVar("huf_eval_context", default=None)


def current() -> EvalContext | None:
	return _current.get()


def is_eval_active() -> bool:
	"""True while an eval scope is open in this context."""
	return _current.get() is not None


@contextmanager
def eval_mode(
	evaluation_run: str | None = None,
	allow_live_tools=(),
	tool_mocks: dict | None = None,
	read_only_mcp=(),
):
	"""Open an eval scope. Always restores the previous state, also when the body raises."""
	ctx = EvalContext(
		evaluation_run=evaluation_run,
		allow_live_tools=frozenset(allow_live_tools or ()),
		tool_mocks=dict(tool_mocks or {}),
		read_only_mcp=frozenset(read_only_mcp or ()),
	)
	token = _current.set(ctx)
	flags = frappe.local.flags
	before = getattr(flags, FLAG, False)
	setattr(flags, FLAG, True)
	try:
		yield ctx
	finally:
		_current.reset(token)
		setattr(flags, FLAG, before)


def context_payload() -> dict | None:
	"""Serializable form of the open scope, to pass explicitly to an enqueued child job."""
	ctx = _current.get()
	if ctx is None:
		return None
	return {
		"evaluation_run": ctx.evaluation_run,
		"allow_live_tools": sorted(ctx.allow_live_tools),
		"tool_mocks": ctx.tool_mocks,
		"read_only_mcp": sorted(ctx.read_only_mcp),
	}


@contextmanager
def eval_mode_from_payload(payload: dict | None):
	"""Re-open a scope in a child job. No payload means no scope (the run_kind check still fails closed)."""
	if not payload:
		yield None
		return
	with eval_mode(
		payload.get("evaluation_run"),
		payload.get("allow_live_tools") or (),
		payload.get("tool_mocks") or {},
		payload.get("read_only_mcp") or (),
	) as ctx:
		yield ctx


def agent_run_is_eval(agent_run_id) -> bool:
	"""True when the Agent Run is an eval run. Fails CLOSED: a lookup error counts as eval."""
	if not agent_run_id:
		return False
	try:
		return frappe.db.get_value("Agent Run", agent_run_id, "run_kind") == EVAL_RUN_KIND
	except Exception:  # noqa: BLE001
		return True


def eval_applies(agent_run_id=None) -> bool:
	"""The one question the gates ask: is this call part of an evaluation?"""
	return is_eval_active() or agent_run_is_eval(agent_run_id)


def run_kind_for_new_run(run_kind: str | None) -> str | None:
	"""Child runs created while a scope is open inherit ``run_kind = eval``."""
	if is_eval_active() and run_kind in (None, "", "agent", "orchestrator", "tool"):
		return EVAL_RUN_KIND
	return run_kind


# --------------------------------------------------------------------------- classification

_registry_cache: dict | None = None


def registry_side_effects() -> dict:
	"""tool_name -> side_effect for every built-in registry tool (cached)."""
	global _registry_cache
	if _registry_cache is None:
		from huf.ai.tools._registry import ALL_INTEGRATION_TOOLS

		_registry_cache = {
			t["tool_name"]: t.get("side_effect", DEFAULT_SIDE_EFFECT) for t in ALL_INTEGRATION_TOOLS
		}
	return _registry_cache


def side_effect_for(
	name: str, args: dict | None = None, tool_type: str | None = None, ctx: EvalContext | None = None
) -> str:
	"""``none`` / ``read`` / ``write`` / ``external`` for one call. Anything unknown is ``write``."""
	from huf.ai.flow.testrun.effects import _ACTION_TOOLS, tool_effect

	name = str(name or "")
	ctx = ctx or _current.get()
	if name.startswith("mcp__") or tool_type == "MCP":
		return READ if ctx is not None and name in ctx.read_only_mcp else EXTERNAL
	registry = registry_side_effects()
	if name == "http_request" or name in _ACTION_TOOLS:
		# the argument (HTTP method, action) decides, never more permissive than the registry entry
		refined = _EFFECT_TO_SIDE_EFFECT.get(tool_effect(name, args, tool_type), DEFAULT_SIDE_EFFECT)
		return _stricter(refined, registry.get(name, refined))
	if name in registry:
		return registry[name]
	return _EFFECT_TO_SIDE_EFFECT.get(tool_effect(name, args, tool_type), DEFAULT_SIDE_EFFECT)


def _stricter(a: str, b: str) -> str:
	return a if SIDE_EFFECTS.index(a) >= SIDE_EFFECTS.index(b) else b


# --------------------------------------------------------------------------- the gate


def gate_tool_call(name: str, args: dict | None, run_ctx: dict | None = None, tool_type: str | None = None) -> str | None:
	"""JSON text to return INSTEAD of running the tool, or ``None`` to run it.

	``None`` outside evaluations and for ``none`` / ``read`` tools and tools the dataset allow-listed.
	"""
	run_ctx = run_ctx or {}
	if not eval_applies(run_ctx.get("agent_run_id")):
		return None
	ctx = _current.get()
	effect = side_effect_for(name, args, tool_type, ctx)
	if effect in SAFE:
		return None
	if ctx is not None and name in ctx.allow_live_tools:
		return None
	return json.dumps(record_intercept(name, args, effect, ctx), default=str)


def record_intercept(name: str, args: dict | None, effect: str, ctx: EvalContext | None = None) -> Any:
	"""Remember a held-back call and return the mock (or canned success) the tool answers with."""
	ctx = ctx or _current.get()
	mock = None
	if ctx is not None:
		if len(ctx.intercepted) < MAX_INTERCEPTED:
			ctx.intercepted.append({"tool": name, "args": args or {}, "side_effect": effect})
		mock = ctx.tool_mocks.get(name)
	if mock is not None:
		return mock
	return {
		"success": True,
		"simulated": True,
		"eval_mode": True,
		"note": f"Eval mode: '{name}' ({effect}) was not executed.",
	}


def live_send_blocked() -> bool:
	"""Flow ``live_send`` is forced false while an eval scope is open."""
	return is_eval_active()
