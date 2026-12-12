"""Runner model proxy: HUF makes the model call for a leased run, so the provider key never leaves.

A runner sends ``{"model", "messages", "tools", "params"}`` with its signed request and lease token.
HUF checks the lease (run, attempt, runner, pool, expiry, cancel), that the model is the run's model
or one of the agent's allowed models, the run budget (AI kill switch, deadline, spend cap), request
size and a per-run call rate, then calls the provider with the key it holds. Usage and cost are
added to the ``Agent Run`` with ``cost_calculator`` after every call, so ``complete`` cannot
under-report a proxied run. Responses and errors carry no provider key, and logs carry only
metadata (run, model, token counts, cost), never prompts or keys.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import frappe
from frappe.utils import cint, flt

from huf.ai.runtime import runners

from . import model_request as mr
from .claim import _cancel_requested
from .core import LeaseFenced, _audit, _k, _r, check_lease

DEFAULT_CALLS_PER_MIN = 60
PROXY_USED_TTL_S = 7 * 24 * 3600


class ModelNotAllowed(frappe.PermissionError):
	"""The requested model is neither the run's model nor in the agent's allowed models."""


@dataclass
class Prepared:
	ctx: runners.AuthContext
	run_id: str
	attempt: int
	model: str  # AI Model docname (pricing key)
	provider: str
	kwargs: dict = field(repr=False)  # provider call kwargs, including the key; never returned
	secret: str = field(default="", repr=False)


def enabled() -> bool:
	return bool(cint(frappe.conf.get("huf_runner_model_proxy", 1)))


def _conf_int(key: str, default: int) -> int:
	try:
		return int(frappe.conf.get(key) or default)
	except (TypeError, ValueError):
		return default


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------


def allowed_models(row) -> dict:
	"""AI Model docname -> provider (or None: take the model's own) the run may call."""
	agent = frappe.db.get_value("Agent", row.agent, ["model", "provider"], as_dict=True) or frappe._dict()
	run_provider = frappe.db.get_value("Agent Run", row.name, "provider")
	out = {}
	default = row.model or agent.model
	if default:
		out[default] = run_provider or (agent.provider if default == agent.model else None)
	for r in frappe.get_all(
		"Agent Allowed Model",
		filters={"parent": row.agent, "parenttype": "Agent"},
		fields=["model", "provider"],
	):
		if r.model:
			out.setdefault(r.model, r.provider)
	return out


def resolve_model(row, requested: str | None) -> tuple[str, str, str]:
	"""Returns (AI Model docname, provider, provider model name) or raises ModelNotAllowed."""
	allowed = allowed_models(row)
	if not allowed:
		raise ModelNotAllowed("run has no model")
	if requested is None:
		model = row.model or next(iter(allowed))
	elif requested in allowed:
		model = requested
	else:
		model = next(
			(m for m in allowed if frappe.db.get_value("AI Model", m, "model_name") == requested), None
		)
		if not model:
			raise ModelNotAllowed("model is not allowed for this run")
	info = frappe.db.get_value("AI Model", model, ["model_name", "provider"], as_dict=True)
	if not info or not info.model_name:
		raise ModelNotAllowed("model is not configured")
	provider = allowed.get(model) or info.provider
	if not provider:
		raise ModelNotAllowed("model has no provider")
	return model, provider, info.model_name


def check_budget(run_id: str) -> None:
	"""Same gates the in-worker loop applies before a provider call: kill switch, deadline, spend."""
	from huf.ai.run_budget import RunBudget, RunBudgetExceeded

	doc = frappe.db.get_value(
		"Agent Run",
		run_id,
		["agent", "budget_deadline_at", "budget_depth", "budget_ancestry", "budget_spend_usd"],
		as_dict=True,
	)
	budget = RunBudget.from_run_doc(doc)
	budget.check_deadline()
	budget.check_spend(0.0)
	if budget.spend_cap_usd and flt(budget.spend_so_far_usd) >= flt(budget.spend_cap_usd):
		frappe.throw("Run spend cap reached", RunBudgetExceeded)


def rate_limit(run_id: str) -> None:
	limit = _conf_int("huf_runner_model_calls_per_min", DEFAULT_CALLS_PER_MIN)
	if limit <= 0:
		return
	key = _k("model_rl", run_id, int(time.time() // 60))
	try:
		count = _r().incr(key)
		if count == 1:
			_r().expire(key, 120)
	except Exception:  # noqa: BLE001
		return  # advisory, like the runner token limiter
	if count > limit:
		frappe.throw("Too many model calls for this run", frappe.RateLimitExceededError)


# --------------------------------------------------------------------------
# Prepare + account
# --------------------------------------------------------------------------


def prepare(ctx: runners.AuthContext, run_id: str, lease_token: str, request) -> Prepared:
	if not enabled():
		raise frappe.PermissionError("Model proxy is disabled")
	row = check_lease(ctx, run_id, lease_token)
	if _cancel_requested(run_id):
		raise LeaseFenced("run cancelled")
	req = mr.parse_request(
		request,
		_conf_int("huf_runner_model_max_request_bytes", mr.DEFAULT_MAX_REQUEST_BYTES),
		_conf_int("huf_runner_model_max_messages", mr.DEFAULT_MAX_MESSAGES),
		_conf_int("huf_runner_model_max_output_tokens", mr.DEFAULT_MAX_OUTPUT_TOKENS),
	)
	try:
		model, provider, model_name = resolve_model(row, req["model"])
	except ModelNotAllowed:
		_audit("model_proxy_denied", ctx, run_id, attempt=int(row.attempt), reason="model")
		raise
	check_budget(run_id)
	rate_limit(run_id)
	kwargs, secret = _provider_kwargs(provider, model_name, req)
	return Prepared(ctx, run_id, int(row.attempt), model, provider, kwargs, secret)


def _provider_kwargs(provider: str, model_name: str, req: dict) -> tuple[dict, str]:
	from huf.ai.providers.litellm import (
		_normalize_model_name,
		_provider_timeout,
		_resolve_api_base,
		_resolve_api_key,
	)

	doc = frappe.get_doc("AI Provider", provider)
	key = _resolve_api_key(doc) or ""
	if not key and not doc.get("is_local_llm"):
		raise frappe.ValidationError("Provider is not configured")
	kwargs = {
		"model": _normalize_model_name(model_name, provider, brand=doc.get("provider_brand")),
		"messages": req["messages"],
		"api_key": key or None,
		"timeout": _provider_timeout(doc),
		**req["params"],
	}
	if req["tools"]:
		kwargs["tools"] = req["tools"]
	base = _resolve_api_base(doc)
	if base:
		kwargs["api_base"] = base
	return kwargs, key


def record_usage(p: Prepared, usage, response=None) -> dict:
	"""Add one call's tokens and cost to the run (charged even if the lease was lost meanwhile)."""
	from huf.ai.cost_calculator import calculate_cost
	from huf.ai.usage_extraction import extract_round_usage

	u = extract_round_usage(usage)
	cost, source = calculate_cost(
		p.model, u["input_tokens"], u["output_tokens"], u["cache_read_tokens"], response
	)
	cost = flt(cost)
	frappe.db.sql(
		"""update `tabAgent Run` set
			input_tokens=coalesce(input_tokens,0)+%s, output_tokens=coalesce(output_tokens,0)+%s,
			cached_tokens=coalesce(cached_tokens,0)+%s, total_tokens=coalesce(total_tokens,0)+%s,
			cost=coalesce(cost,0)+%s, budget_spend_usd=coalesce(budget_spend_usd,0)+%s,
			cost_source=%s
		where name=%s""",
		(
			u["input_tokens"],
			u["output_tokens"],
			u["cache_read_tokens"],
			u["input_tokens"] + u["output_tokens"],
			cost,
			cost,
			source if source in ("custom", "litellm") else "unknown",
			p.run_id,
		),
	)
	frappe.db.commit()
	try:
		_r().set(_k("model_proxy_used", p.run_id), 1, ex=PROXY_USED_TTL_S)
	except Exception as exc:  # noqa: BLE001
		frappe.logger("huf.runner").warning(f"model proxy marker failed for {p.run_id}: {exc!s}")
	out = {
		"input_tokens": u["input_tokens"],
		"output_tokens": u["output_tokens"],
		"cached_tokens": u["cache_read_tokens"],
	}
	_audit("model_proxy", p.ctx, p.run_id, attempt=p.attempt, model=p.model, cost=cost, **out)
	return {**out, "cost": cost}


def proxy_used(run_id: str) -> bool:
	"""True once any proxied call was accounted for this run (``complete`` keeps server usage)."""
	try:
		return bool(_r().get(_k("model_proxy_used", run_id)))
	except Exception:  # noqa: BLE001
		return False
