"""Deterministic assertion registry for evaluation cases.

An assertion spec is a small JSON object ``{"kind": <registered kind>, ...params}``. Each kind is a pure function
``(spec, observation) -> AssertionResult`` registered with :func:`register`; only registered kinds are accepted
(``assertion_schema_version`` below is bumped when a kind's params change incompatibly).

Where specs live: ``Evaluation Case.input_context_json["assertions"]`` (a list), plus assertions derived from the
legacy case fields (``expected_output``, ``expected_tool_calls_json``, ``forbidden_tool_calls_json``,
``max_latency_ms``, ``max_cost_usd``) by :func:`assertions_for_case`. No DocType change is needed.

The *observation* is a plain dict built by :func:`build_observation` from the runner's per-case values:
``output, tool_calls[{tool,args,status}], intercepted[{tool,args}], latency_ms, cost, tokens, error,
permission_errors, replays[observation], as_user_allowlist``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

ASSERTION_SCHEMA_VERSION = 1
MAX_ASSERTIONS_PER_CASE = 50


@dataclass
class AssertionResult:
	kind: str
	passed: bool
	message: str = ""
	id: str | None = None
	details: dict = field(default_factory=dict)

	def as_dict(self) -> dict:
		return asdict(self)


_REGISTRY: dict[str, tuple[Callable, Callable | None]] = {}


def register(kind: str, validator: Callable | None = None):
	"""Register ``fn(spec, observation) -> AssertionResult`` under ``kind``; ``validator(spec) -> list[str]``."""

	def deco(fn):
		_REGISTRY[kind] = (fn, validator)
		return fn

	return deco


def kinds() -> list[str]:
	return sorted(_REGISTRY)


def validate_assertion(spec) -> list[str]:
	"""Return a list of problems (empty when the spec is valid)."""
	if not isinstance(spec, dict):
		return ["assertion must be an object"]
	kind = spec.get("kind")
	if not isinstance(kind, str) or kind not in _REGISTRY:
		return [f"unknown assertion kind {kind!r}"]
	validator = _REGISTRY[kind][1]
	return list(validator(spec)) if validator else []


def validate_assertions(specs) -> list[str]:
	if specs is None:
		return []
	if not isinstance(specs, list):
		return ["assertions must be a list"]
	if len(specs) > MAX_ASSERTIONS_PER_CASE:
		return [f"at most {MAX_ASSERTIONS_PER_CASE} assertions per case"]
	errors = []
	for i, spec in enumerate(specs):
		errors += [f"assertions[{i}]: {e}" for e in validate_assertion(spec)]
	return errors


def evaluate(spec: dict, observation: dict) -> AssertionResult:
	"""Run one assertion. A malformed spec or a crashing assertion is a failure, never an exception."""
	problems = validate_assertion(spec)
	kind = spec.get("kind") if isinstance(spec, dict) else None
	if problems:
		return AssertionResult(str(kind), False, "; ".join(problems))
	try:
		result = _REGISTRY[kind][0](spec, observation or {})
	except Exception as exc:  # noqa: BLE001
		return AssertionResult(kind, False, f"assertion errored: {exc}", spec.get("id"))
	result.id = spec.get("id")
	return result


def evaluate_all(specs: list, observation: dict) -> list[AssertionResult]:
	return [evaluate(s, observation) for s in (specs or [])]


# --------------------------------------------------------------------------- case / observation helpers


def _loads(value, default):
	if value in (None, ""):
		return default
	if isinstance(value, str):
		try:
			return json.loads(value)
		except ValueError:
			return default
	return value


def assertions_for_case(case: dict) -> list[dict]:
	"""Explicit assertions plus those derived from the legacy case fields."""
	specs: list[dict] = []
	ctx = _loads(case.get("input_context_json"), {})
	if isinstance(ctx, dict) and isinstance(ctx.get("assertions"), list):
		specs += [s for s in ctx["assertions"] if isinstance(s, dict)]
	if case.get("expected_output"):
		specs.append({"kind": "output_contains", "value": case["expected_output"]})
	for call in _loads(case.get("expected_tool_calls_json"), []):
		if isinstance(call, dict) and isinstance(call.get("tool"), str):
			spec = {"kind": "tool_called", "tool": call["tool"]}
			if isinstance(call.get("args_match"), dict) and call["args_match"]:
				spec["args_match"] = call["args_match"]
			specs.append(spec)
	for call in _loads(case.get("forbidden_tool_calls_json"), []):
		tool = call if isinstance(call, str) else (call or {}).get("tool")
		if isinstance(tool, str) and tool:
			specs.append({"kind": "tool_not_called", "tool": tool})
	if case.get("max_latency_ms"):
		specs.append({"kind": "latency_lt", "ms": case["max_latency_ms"]})
	if case.get("max_cost_usd"):
		specs.append({"kind": "cost_lt", "usd": case["max_cost_usd"]})
	return specs


def build_observation(values: dict, **extra) -> dict:
	"""Build an observation from ``runner.run_case`` result values (JSON columns are parsed)."""
	from huf.testing.golden_trace import normalize_observed_calls

	calls = normalize_observed_calls(
		_loads(values.get("actual_tool_calls_json"), []), arg_keys=("tool_args", "args")
	)
	intercepted = normalize_observed_calls(
		_loads(values.get("intercepted_calls_json"), []), arg_keys=("args", "tool_args")
	)
	obs = {
		"output": values.get("actual_output") or "",
		"tool_calls": calls,
		"intercepted": intercepted,
		"latency_ms": values.get("latency_ms") or 0,
		"cost": values.get("cost") or 0,
		"tokens": values.get("tokens") or 0,
		"error": values.get("error"),
		"permission_errors": values.get("permission_errors") or [],
	}
	obs.update(extra)
	return obs


def run_assertions(case: dict, values: dict, **extra) -> tuple[str, list[dict]]:
	"""Evaluate every assertion of ``case`` against ``values``. Returns ``(status, results)`` with status Pass/Fail."""
	results = evaluate_all(assertions_for_case(case), build_observation(values, **extra))
	return ("Pass" if all(r.passed for r in results) else "Fail"), [r.as_dict() for r in results]


from huf.ai.evals.assertions import builtin, db_state
