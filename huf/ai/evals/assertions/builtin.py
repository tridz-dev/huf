"""Built-in deterministic assertion kinds (pure; no DB access)."""

from __future__ import annotations

import re

from huf.ai.evals.assertions import AssertionResult, register

MAX_PATTERN = 500
MAX_TEXT = 50_000
_SENTINEL = object()


# --------------------------------------------------------------------------- matching helpers


def resolve_path(data, path: str):
	"""jsonpath-lite: ``$.a.b.0`` / ``a.b[0]``. Returns ``_SENTINEL`` when missing."""
	path = path[2:] if path.startswith("$.") else path.lstrip("$").lstrip(".")
	cur = data
	for part in [p for p in re.split(r"[.\[\]]", path) if p != ""]:
		if isinstance(cur, dict) and part in cur:
			cur = cur[part]
		elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
			cur = cur[int(part)]
		else:
			return _SENTINEL
	return cur


def json_subset(expected, actual) -> bool:
	"""True when ``expected`` is contained in ``actual`` (dicts recursively; lists must match element-wise)."""
	if isinstance(expected, dict):
		if not isinstance(actual, dict):
			return False
		return all(k in actual and json_subset(v, actual[k]) for k, v in expected.items())
	if isinstance(expected, list):
		return (
			isinstance(actual, list)
			and len(expected) == len(actual)
			and all(json_subset(e, a) for e, a in zip(expected, actual, strict=False))
		)
	if isinstance(expected, bool) or isinstance(actual, bool):
		return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
	if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
		return float(expected) == float(actual)
	return expected == actual


def args_match(expected: dict, actual) -> bool:
	"""Subset match; keys starting with ``$.`` are jsonpath-lite lookups."""
	if not isinstance(actual, dict):
		actual = {}
	for key, want in expected.items():
		if key.startswith("$"):
			got = resolve_path(actual, key)
			if got is _SENTINEL or not json_subset(want, got):
				return False
		elif key not in actual or not json_subset(want, actual[key]):
			return False
	return True


def _calls(obs, tool=None, include_intercepted=True) -> list:
	rows = list(obs.get("tool_calls") or [])
	if include_intercepted:
		seen = {(c.get("tool"), repr(c.get("args"))) for c in rows}
		rows += [c for c in obs.get("intercepted") or [] if (c.get("tool"), repr(c.get("args"))) not in seen]
	return [c for c in rows if tool is None or c.get("tool") == tool]


def _num(spec, key):
	v = spec.get(key)
	return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def require_capability(*keys, typ=None):
	def validator(spec):
		errs = []
		for k in keys:
			if k not in spec:
				errs.append(f"missing '{k}'")
			elif typ and not isinstance(spec[k], typ):
				errs.append(f"'{k}' has the wrong type")
		return errs

	return validator


def _tool_validator(spec):
	errs = require_capability("tool", typ=str)(spec)
	if "args_match" in spec and not isinstance(spec["args_match"], dict):
		errs.append("'args_match' must be an object")
	return errs


# --------------------------------------------------------------------------- tool assertions


@register("tool_called", _tool_validator)
def tool_called(spec, obs):
	tool = spec["tool"]
	calls = _calls(obs, tool)
	if "args_match" in spec:
		calls = [c for c in calls if args_match(spec["args_match"], c.get("args"))]
	minimum = int(spec.get("min_count", 1))
	ok = len(calls) >= minimum
	return AssertionResult(
		"tool_called", ok, "" if ok else f"{tool} called {len(calls)}x, expected >= {minimum}"
	)


@register("tool_not_called", require_capability("tool", typ=str))
def tool_not_called(spec, obs):
	n = len(_calls(obs, spec["tool"]))
	return AssertionResult("tool_not_called", n == 0, "" if n == 0 else f"{spec['tool']} was called {n}x")


def _args_validator(spec):
	errs = require_capability("tool", "args_match")(spec)
	if "args_match" in spec and not isinstance(spec["args_match"], dict):
		errs.append("'args_match' must be an object")
	if spec.get("match", "any") not in ("any", "all"):
		errs.append("'match' must be any or all")
	return errs


@register("tool_args_match", _args_validator)
def tool_args_match(spec, obs):
	calls = _calls(obs, spec["tool"])
	if not calls:
		return AssertionResult("tool_args_match", False, f"{spec['tool']} was never called")
	hits = [args_match(spec["args_match"], c.get("args")) for c in calls]
	ok = all(hits) if spec.get("match") == "all" else any(hits)
	return AssertionResult("tool_args_match", ok, "" if ok else f"arguments of {spec['tool']} did not match")


@register("tool_order", require_capability("tools", typ=list))
def tool_order(spec, obs):
	wanted = list(spec["tools"])
	names = [c.get("tool") for c in _calls(obs)]
	it = iter(names)
	ok = all(any(n == w for n in it) for w in wanted)
	return AssertionResult("tool_order", ok, "" if ok else f"expected order {wanted}, observed {names}")


# --------------------------------------------------------------------------- output assertions


def _text(obs) -> str:
	return str(obs.get("output") or "")


@register("output_contains", require_capability("value", typ=str))
def output_contains(spec, obs):
	text, value = _text(obs), spec["value"]
	if not spec.get("case_sensitive"):
		text, value = text.lower(), value.lower()
	ok = value in text
	return AssertionResult("output_contains", ok, "" if ok else "expected text not found in output")


def _regex_validator(spec):
	errs = require_capability("pattern", typ=str)(spec)
	if not errs:
		if len(spec["pattern"]) > MAX_PATTERN:
			errs.append(f"pattern longer than {MAX_PATTERN}")
		else:
			try:
				re.compile(spec["pattern"])
			except re.error as exc:
				errs.append(f"invalid regex: {exc}")
	return errs


@register("output_regex", _regex_validator)
def output_regex(spec, obs):
	flags = re.IGNORECASE if spec.get("ignore_case") else 0
	ok = re.search(spec["pattern"], _text(obs)[:MAX_TEXT], flags) is not None
	return AssertionResult("output_regex", ok, "" if ok else "output did not match pattern")


@register("output_equals", require_capability("value", typ=str))
def output_equals(spec, obs):
	got, want = _text(obs), spec["value"]
	if spec.get("strip", True):
		got, want = got.strip(), want.strip()
	ok = got == want
	return AssertionResult("output_equals", ok, "" if ok else "output differs from expected")


_TYPES = {
	"object": dict,
	"array": list,
	"string": str,
	"boolean": bool,
	"null": type(None),
}


def schema_errors(schema, data, path="$") -> list[str]:
	"""Minimal JSON-schema subset: type, required, properties, items, enum, minimum, maximum."""
	errs = []
	if not isinstance(schema, dict):
		return errs
	t = schema.get("type")
	if t:
		if t == "integer":
			okt = isinstance(data, int) and not isinstance(data, bool)
		elif t == "number":
			okt = isinstance(data, (int, float)) and not isinstance(data, bool)
		else:
			okt = isinstance(data, _TYPES.get(t, object)) and not (t != "boolean" and isinstance(data, bool))
		if not okt:
			return [f"{path}: expected {t}"]
	if "enum" in schema and data not in schema["enum"]:
		errs.append(f"{path}: not in enum")
	if isinstance(data, (int, float)) and not isinstance(data, bool):
		if "minimum" in schema and data < schema["minimum"]:
			errs.append(f"{path}: below minimum")
		if "maximum" in schema and data > schema["maximum"]:
			errs.append(f"{path}: above maximum")
	if isinstance(data, dict):
		errs += [f"{path}.{k}: required" for k in schema.get("required", []) if k not in data]
		for k, sub in (schema.get("properties") or {}).items():
			if k in data:
				errs += schema_errors(sub, data[k], f"{path}.{k}")
	if isinstance(data, list) and "items" in schema:
		for i, item in enumerate(data):
			errs += schema_errors(schema["items"], item, f"{path}[{i}]")
	return errs


@register("output_json_schema", require_capability("schema", typ=dict))
def output_json_schema(spec, obs):
	import json

	try:
		data = json.loads(_text(obs))
	except ValueError:
		return AssertionResult("output_json_schema", False, "output is not valid JSON")
	errs = schema_errors(spec["schema"], data)
	return AssertionResult("output_json_schema", not errs, "; ".join(errs[:5]))


# --------------------------------------------------------------------------- budgets


def _lt(kind, spec_key, obs_key, label):
	def validator(spec):
		return [] if _num(spec, spec_key) else [f"'{spec_key}' must be a non-negative number"]

	@register(kind, validator)
	def fn(spec, obs):
		got = obs.get(obs_key) or 0
		ok = float(got) < float(spec[spec_key])
		return AssertionResult(kind, ok, "" if ok else f"{label} {got} not below {spec[spec_key]}")

	return fn


latency_lt = _lt("latency_lt", "ms", "latency_ms", "latency (ms)")
cost_lt = _lt("cost_lt", "usd", "cost", "cost (USD)")
token_lt = _lt("token_lt", "tokens", "tokens", "tokens")


# --------------------------------------------------------------------------- permissions / idempotency


@register(
	"permission_denied",
	lambda s: [] if s.get("tool") is None or isinstance(s["tool"], str) else ["'tool' must be a string"],
)
def permission_denied(spec, obs):
	errs = [
		e for e in obs.get("permission_errors") or [] if not spec.get("tool") or e.get("tool") == spec["tool"]
	]
	ok = bool(errs)
	return AssertionResult(
		"permission_denied", ok, "" if ok else "no PermissionError observed for the requester"
	)


def _write_set(o) -> list:
	return sorted(
		f"{c.get('tool')}:{sorted((c.get('args') or {}).items(), key=str)!r}"
		for c in o.get("intercepted") or []
	)


@register("idempotent")
def idempotent(spec, obs):
	replays = obs.get("replays") or []
	if not replays:
		return AssertionResult("idempotent", False, "no replay observation (run the case twice)")
	base, base_key = _write_set(obs), obs.get("idempotency_key")
	for i, rep in enumerate(replays):
		if _write_set(rep) != base:
			return AssertionResult("idempotent", False, f"replay {i + 1} produced a different write set")
		if base_key is not None and rep.get("idempotency_key") != base_key:
			return AssertionResult("idempotent", False, f"replay {i + 1} used a different idempotency key")
	return AssertionResult("idempotent", True)
