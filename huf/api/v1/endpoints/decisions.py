"""Decision Runtime endpoints for the Huf public developer API (v1), contract 2.8.

Every handler checks the credential scope AND the key owner's capability
(`decisions:read|run` -> decision.run, `evaluate` -> decision.author, `admin` ->
decision.admin), honours the kill switch for anything that runs a model, and
raises the v1 error envelope with the decision-specific codes below.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import frappe

from huf.ai.decision import service
from huf.ai.decision import evaluation as eval_mod
from huf.ai.decision.api import read as read_api
from huf.ai.decision.api import run as run_api
from huf.ai.decision.api.common import rest_has_access, strip_admin_fields
from huf.ai.decision.types import CandidateSource, Option
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints.decision_errors import (  # noqa: F401  (re-exported)
	ApiAccessDeniedError,
	DecisionRuntimeDisabledError,
	DecisionFailedError,
	DeploymentUnavailableError,
	IdempotencyConflictError,
	InvalidRequestError,
	NotImplementedApiError,
	PayloadTooLargeError,
	PolicyNotFoundError,
	ScopeMissingError,
)
from huf.api.v1.decision_request import (  # noqa: F401  (re-exported)
	MAX_BODY_BYTES,
	RUN_FIELDS,
	_parse_date,
	_parse_options,
	parse_run_request,
	request_body,
)
from huf.api.v1.errors import AuthorizationError, NotFoundError
from huf.api.v1.responses import (
	IDEMPOTENT_REPLAYED_HEADER,
	add_response_header,
	normalize_limit,
	paginated_response,
)

IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60
DEFAULT_RATE_LIMIT_PER_MIN = 60
MAX_IDEMPOTENCY_KEY_LENGTH = 200
PROVIDER_FAILURES = frozenset(
	{"unavailable", "authentication_failed", "timeout", "invalid_response", "rate_limited", "throughput_budget_exhausted"}
)
ADMIN_CALL_FIELDS = ("answer_json", "state_snapshot", "question_snapshot", "state_hash")



def authorize(context: RequestContext, scope: str) -> None:
	"""Scope first (`scope_missing`), then the owner's capability (`authorization_failed`)."""
	if context.credential_scopes is not None and scope not in context.credential_scopes:
		raise ScopeMissingError(f"This API key does not have the '{scope}' scope.")
	if not rest_has_access(None, context.user, scope):
		raise AuthorizationError("The key owner is not permitted to use the decision runtime this way.")


def has_admin(context: RequestContext) -> bool:
	return rest_has_access(context.credential_scopes, context.user, "decisions:admin")


def require_runtime_enabled() -> None:
	if not service.is_runtime_enabled():
		raise DecisionRuntimeDisabledError()


def agent_setting(fieldname: str) -> Any:
	"""Read an Agent Settings field, or None while the field is not in the schema yet (REQUESTS L6-1).

	``frappe.db.get_single_value`` throws for an unknown field, which would break every request.
	"""
	if not frappe.get_meta("Agent Settings").has_field(fieldname):
		return None
	return frappe.db.get_single_value("Agent Settings", fieldname)


def enforce_rate_limit(context: RequestContext, policy: str | None) -> None:
	"""Per API key and policy, `Agent Settings.decision_api_rate_limit_per_min` (default 60)."""
	if context.auth_mode != AuthMode.API_KEY:
		return
	from huf.api.v1.router import _hit_rate_limit

	configured = agent_setting("decision_api_rate_limit_per_min")
	limit = int(configured) if configured else DEFAULT_RATE_LIMIT_PER_MIN
	counter = f"huf-decision-api:{context.credential_id or context.user}:{policy or 'adhoc'}"
	_hit_rate_limit(counter, limit, ip_based=False)


def _exposed_policy(name: str) -> Any:
	if not name or not frappe.db.exists("Decision Policy", name):
		raise PolicyNotFoundError(f"Policy '{name}' was not found.")
	doc = frappe.db.get_value(
		"Decision Policy", name,
		["name", "enabled", "allow_api_access", "purpose", "description", "default_model",
		 "current_version", "schema_version", "fingerprint"],
		as_dict=True,
	)
	if not doc.enabled:
		raise PolicyNotFoundError(f"Policy '{name}' was not found.")
	if not doc.allow_api_access:
		raise ApiAccessDeniedError(f"Policy '{name}' does not allow API access.")
	return doc


# -- run ---------------------------------------------------------------------------------------


def _idempotency_key() -> str | None:
	value = (frappe.request.headers.get("Idempotency-Key") if frappe.request else None) or ""
	value = value.strip()
	if len(value) > MAX_IDEMPOTENCY_KEY_LENGTH:
		raise InvalidRequestError("Idempotency-Key must be at most 200 characters.")
	return value or None


def resolve_deployment(ref: str) -> tuple[str, str]:
	"""Map a deployment docname or key to ``(deployment docname, decision model docname)``."""
	row = frappe.db.get_value("Decision Deployment", ref, ["name", "decision_model"], as_dict=True)
	if not row:
		row = frappe.db.get_value(
			"Decision Deployment", {"deployment_name": ref}, ["name", "decision_model"], as_dict=True
		)
	if not row:
		raise DeploymentUnavailableError(f"Deployment '{ref}' was not found.")
	return row.name, row.decision_model


def _resolve_version(policy: str, version: Any) -> str | None:
	if version is None or version == "":
		return None
	if isinstance(version, int) or str(version).isdigit():
		name = frappe.db.get_value(
			"Decision Policy Version", {"policy": policy, "version_number": int(version)}, "name"
		)
	else:
		name = frappe.db.get_value("Decision Policy Version", {"policy": policy, "name": str(version)}, "name")
	if not name:
		raise PolicyNotFoundError(f"Policy '{policy}' has no version '{version}'.")
	return name


def _execute_run(context: RequestContext, parsed: dict, admin: bool, key: str | None) -> dict:
	pinned = definition = decision_model = None
	if parsed["deployment"]:
		pinned, decision_model = resolve_deployment(parsed["deployment"])
	if parsed["questions"]:
		definition = {"policy_id": "adhoc-api", "questions": parsed["questions"]}
	candidates = tuple(parsed["candidates"])
	try:
		result = run_api.run_for_caller(
			policy=parsed["policy"],
			definition=definition,
			decision_model=decision_model if definition else None,
			state=parsed["state"],
			candidates=tuple(Option(id=c["id"], description=c["description"]) for c in candidates),
			candidate_source=CandidateSource.MODEL_SUPPLIED_CANDIDATES if candidates else CandidateSource.POLICY_OPTIONS,
			candidate_resolver_id="rest_api_v1" if candidates else None,
			policy_version=_resolve_version(parsed["policy"], parsed["policy_version"]) if parsed["policy"] else None,
			pinned_deployment=pinned,
			surface="API",
			origin_type="API",
			include_raw=admin,
			stamp_key=False,
		)
	except (ValueError, TypeError) as exc:
		raise InvalidRequestError(str(exc)) from exc
	except frappe.DoesNotExistError as exc:
		raise PolicyNotFoundError() from exc
	except frappe.PermissionError as exc:
		raise ApiAccessDeniedError() from exc
	except Exception as exc:
		if type(exc).__name__ == "DecisionError":
			raise InvalidRequestError(str(exc)) from exc
		raise
	if result["status"] == "disabled":
		raise DecisionRuntimeDisabledError()
	if result["status"] in PROVIDER_FAILURES and not result.get("fallback_action"):
		raise DeploymentUnavailableError(f"The decision failed with status '{result['status']}'.")
	if result["status"] == "failed" and not result.get("fallback_action"):
		code = ((result.get("response") or {}).get("error_code")) or "unknown"
		raise DecisionFailedError(f"The decision failed ({code}). Decision call: {result.get('decision_call')}.")
	run_api.stamp_call(
		result.get("decision_call"),
		idempotency_key=key,
		api_key=context.credential_id if context.auth_mode == AuthMode.API_KEY else None,
		origin_ref=parsed["metadata"].get("origin_ref"),
	)
	if parsed["metadata"]:
		result["metadata"] = parsed["metadata"]
	return result


def _body_hash(body: dict) -> str:
	return hashlib.sha256(json.dumps(body, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


# The lock covers one run, which the service bounds with a wall-clock deadline (surface budgets
# are 1.5-3 s; transports narrow every provider timeout to the remaining budget). The lock must
# outlive that deadline plus persistence, or a slow run could be duplicated by its own retry.
IDEMPOTENCY_LOCK_SECONDS = max(
	120, int(max(getattr(service, "_SURFACE_LATENCY_BUDGET_MS", {}).values(), default=0) / 1000) + 60
)
IDEMPOTENCY_LOCK_WAIT_SECONDS = 30


def _credential_scope(context: RequestContext) -> str:
	"""The credential that owns an idempotency record (API key id, or the session itself)."""
	return context.credential_id if context.auth_mode == AuthMode.API_KEY and context.credential_id else ""


def _replay_for_caller(context: RequestContext, result: dict) -> dict:
	"""Strip admin-only fields the caller no longer holds (the handler already authorized this request)."""
	if not has_admin(context):
		return strip_admin_fields(result)
	return result


def _with_idempotency(context: RequestContext, key: str, body: dict, fn) -> dict:
	"""Serialize per (user, credential, key) across hosts; replay for 24h, 409 on a different body.

	The key's namespace is (user, credential): another credential of the same user reusing the
	key is a fresh, independent request (never a replay, never a 409). A replay returns the same
	body as the live response plus the ``Idempotent-Replayed: true`` header.

	The Redis-backed lock serializes concurrent requests on every host. The cache entry holds
	the full response; once it is gone the Decision Call row (stamped with the key, the API key
	and the body hash) is the source of truth, and it is checked against the body hash too.
	"""
	scope = _credential_scope(context)
	digest = hashlib.sha256(f"{context.user}:{scope}:{key}".encode()).hexdigest()[:40]
	cache_key = f"huf_dr_idem:{digest}"
	body_hash = _body_hash(body)
	lock = frappe.cache.lock(
		f"huf_dr_idem_lock:{digest}", timeout=IDEMPOTENCY_LOCK_SECONDS, blocking_timeout=IDEMPOTENCY_LOCK_WAIT_SECONDS
	)
	if not lock.acquire():
		raise IdempotencyConflictError("A request with this Idempotency-Key is still in progress.")
	try:
		stored = frappe.cache.get_value(cache_key)
		if stored:
			if stored["hash"] != body_hash:
				raise IdempotencyConflictError()
			add_response_header(IDEMPOTENT_REPLAYED_HEADER, "true")
			return _replay_for_caller(context, stored["response"])
		prior = run_api.find_call_for_key(context.user, key, scope or None)
		if prior:
			if prior.get("request_hash") != body_hash:
				raise IdempotencyConflictError()
			add_response_header(IDEMPOTENT_REPLAYED_HEADER, "true")
			return _replay_for_caller(context, run_api.rebuild_response(prior["name"]))
		result = fn()
		call = result.get("decision_call")
		if call:
			run_api.stamp_call(call, request_hash=body_hash)
		frappe.cache.set_value(
			cache_key, {"hash": body_hash, "response": result}, expires_in_sec=IDEMPOTENCY_TTL_SECONDS
		)
		return result
	finally:
		try:
			lock.release()
		except Exception:
			pass  # lock expired or already released


def handle_run_decision(context: RequestContext, **_params) -> dict:
	"""POST /decisions/run"""
	authorize(context, "decisions:run")
	body = request_body()
	parsed = parse_run_request(body)
	admin = has_admin(context)
	if (parsed["questions"] or parsed["deployment"]) and not admin:
		raise ScopeMissingError("Ad-hoc questions and deployment pins need the 'decisions:admin' scope and capability.")
	require_runtime_enabled()
	if parsed["policy"]:
		_exposed_policy(parsed["policy"])
	key = _idempotency_key()

	def run() -> dict:
		enforce_rate_limit(context, parsed["policy"])
		return _execute_run(context, parsed, admin, key)

	return _with_idempotency(context, key, body, run) if key else run()


# -- calls -------------------------------------------------------------------------------------


def _page_args() -> tuple[int, int]:
	form = frappe.local.form_dict
	limit = normalize_limit(form.get("limit"))
	try:
		start = max(int(form.get("cursor") or 0), 0)
	except (TypeError, ValueError):
		raise InvalidRequestError("cursor is invalid.")
	return limit, start


def _round_latency(row: dict) -> None:
	if isinstance(row, dict) and "latency_ms" in row:
		row["latency_ms"] = run_api.round_latency(row["latency_ms"])


def handle_list_calls(context: RequestContext, **_params) -> dict:
	"""GET /decisions/calls"""
	authorize(context, "decisions:read")
	form = frappe.local.form_dict
	limit, start = _page_args()
	filters = {k: form[k] for k in ("policy", "policy_version", "status", "surface", "mode") if form.get(k)}
	if not has_admin(context):
		filters["owner_user"] = context.user
	page = read_api.list_decision_calls(filters=filters, limit_start=start, limit_page_length=limit)
	for row in page["rows"]:
		_round_latency(row)
	more = start + len(page["rows"]) < page["total"]
	return paginated_response(page["rows"], limit, str(start + limit) if more else None)


def handle_get_call(context: RequestContext, call_id: str) -> dict:
	"""GET /decisions/calls/{call_id}"""
	authorize(context, "decisions:read")
	try:
		data = read_api.get_decision_call(call_id)
	except (frappe.PermissionError, frappe.DoesNotExistError) as exc:
		raise NotFoundError(f"Decision call '{call_id}' was not found.") from exc
	_round_latency(data)
	admin = has_admin(context)
	if not admin and data.get("owner_user") != context.user:
		raise NotFoundError(f"Decision call '{call_id}' was not found.")
	if not admin:
		for field in ADMIN_CALL_FIELDS:
			data.pop(field, None)
	return data


# -- policies and models -----------------------------------------------------------------------


def _policy_questions(version: str | None) -> list[dict]:
	if not version:
		return []
	try:
		definition = json.loads(frappe.db.get_value("Decision Policy Version", version, "definition_json") or "{}")
	except ValueError:
		return []
	keys = ("id", "kind", "instructions", "options", "allow_none")
	return [{k: q[k] for k in keys if k in q} for q in definition.get("questions", []) if isinstance(q, dict)]


def handle_list_policies(context: RequestContext, **_params) -> dict:
	"""GET /decisions/policies (only policies with allow_api_access=1)"""
	authorize(context, "decisions:read")
	limit, start = _page_args()
	rows = frappe.get_all(
		"Decision Policy",
		filters={"enabled": 1, "allow_api_access": 1},
		fields=["name", "purpose", "description", "default_model", "current_version", "schema_version", "fingerprint"],
		order_by="name asc",
		limit_start=start,
		limit_page_length=limit + 1,
	)
	more = len(rows) > limit
	return paginated_response(rows[:limit], limit, str(start + limit) if more else None)


def handle_get_policy(context: RequestContext, policy_name: str) -> dict:
	"""GET /decisions/policies/{policy_name}"""
	authorize(context, "decisions:read")
	doc = dict(_exposed_policy(policy_name))
	for field in ("enabled", "allow_api_access"):
		doc.pop(field, None)
	doc["questions"] = _policy_questions(doc.get("current_version"))
	return doc


def handle_list_policy_versions(context: RequestContext, policy_name: str) -> dict:
	"""GET /decisions/policies/{policy_name}/versions"""
	authorize(context, "decisions:read")
	policy = _exposed_policy(policy_name)
	rows = frappe.get_all(
		"Decision Policy Version",
		filters={"policy": policy_name, "status": ["in", ["Published", "Retired"]]},
		fields=["name", "version_number", "status", "published_at", "fingerprint", "schema_version"],
		order_by="version_number desc",
	)
	for row in rows:
		row["is_active"] = row["name"] == policy.current_version
		published_at = row.get("published_at")
		row["published_at"] = read_api.to_utc_iso(published_at)
	return {"items": rows}


def handle_list_models(context: RequestContext, **_params) -> dict:
	"""GET /decisions/models (deployments and non-enabled models only with decisions:admin)"""
	authorize(context, "decisions:read")
	admin = has_admin(context)
	models = read_api.list_decision_models()
	if not admin:
		models = [{k: v for k, v in m.items() if k != "deployments"} for m in models if m.get("enabled")]
	return {"items": models}


# -- evaluations -------------------------------------------------------------------------------


def _authorize_eval(context: RequestContext) -> None:
	authorize(context, "decisions:evaluate")
	if not rest_has_access(None, context.user, "decisions:run"):
		raise AuthorizationError("The key owner may not run decisions.")


def handle_start_eval_run(context: RequestContext, eval_set: str) -> dict:
	"""POST /decisions/evals/{eval_set}/runs"""
	_authorize_eval(context)
	body = request_body()
	deployments, version = body.get("deployments"), body.get("policy_version")
	if set(body) - {"deployments", "policy_version"}:
		raise InvalidRequestError("Unknown fields in the evaluation request.")
	if not isinstance(deployments, list) or not 1 <= len(deployments) <= 20 or not all(
		isinstance(d, str) and d for d in deployments
	):
		raise InvalidRequestError("deployments must be a list of 1 to 20 deployment keys.")
	if version is not None and not isinstance(version, int):
		raise InvalidRequestError("policy_version must be an integer.")
	require_runtime_enabled()
	try:
		return eval_mod.start_eval_run(eval_set, deployments, version)
	except NotImplementedError as exc:
		raise NotImplementedApiError() from exc
	except frappe.DoesNotExistError as exc:
		raise NotFoundError(f"Eval set '{eval_set}' was not found.") from exc
	except frappe.PermissionError as exc:
		raise AuthorizationError() from exc


def handle_get_eval_run(context: RequestContext, run_id: str) -> dict:
	"""GET /decisions/evals/runs/{run_id}"""
	_authorize_eval(context)
	owner = frappe.db.get_value("Decision Eval Run", run_id, "owner")
	if owner is None or (owner != context.user and not has_admin(context)):
		raise NotFoundError(f"Eval run '{run_id}' was not found.")
	try:
		return {"eval_run": run_id, **eval_mod.get_eval_run(run_id)}
	except NotImplementedError as exc:
		raise NotImplementedApiError() from exc
	except frappe.DoesNotExistError as exc:
		raise NotFoundError(f"Eval run '{run_id}' was not found.") from exc
	except frappe.PermissionError as exc:
		raise AuthorizationError() from exc


def handle_stats(context: RequestContext, **_params) -> dict:
	"""GET /decisions/stats?policy=..."""
	authorize(context, "decisions:read")
	form = frappe.local.form_dict
	policy = form.get("policy")
	if not policy:
		raise InvalidRequestError("policy is required.")
	_exposed_policy(policy)
	from_date, to_date = _parse_date(form.get("from_date"), "from_date"), _parse_date(form.get("to_date"), "to_date")
	return eval_mod.get_policy_metrics(
		owner_user=None if has_admin(context) else context.user,
		policy=policy,
		policy_version=_resolve_version(policy, form.get("policy_version")),
		surface=form.get("surface"),
		from_date=from_date,
		to_date=to_date,
	)



# -- JSON-safe responses -----------------------------------------------------------------------


def _json_safe(handler):
	"""Make a handler's result serializable by the v1 router (``json.dumps``, no custom default)."""
	import functools

	@functools.wraps(handler)
	def wrapper(*args, **kwargs):
		return read_api.jsonable(handler(*args, **kwargs))

	return wrapper


for _name in [n for n in list(globals()) if n.startswith("handle_")]:
	globals()[_name] = _json_safe(globals()[_name])
del _name
