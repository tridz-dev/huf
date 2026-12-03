"""Whitelisted evaluation APIs. All gated by the ``huf_evals_enabled`` flag."""

import frappe
from frappe import _
from frappe.utils import flt

from huf.ai.evals import dataset_io
from huf.ai.evals.flags import require_evals_enabled
from huf.permissions import has_capability

_ALLOWED_EXT = {"csv": (".csv",), "json": (".json",)}


def require_capability(capability: str) -> None:
	require_evals_enabled()
	if not has_capability(frappe.session.user, capability):
		frappe.throw(_("You do not have the {0} capability.").format(capability), frappe.PermissionError)


def _read_file(file_url: str, fmt: str) -> str:
	file_doc = frappe.get_doc("File", {"file_url": file_url})
	frappe.has_permission("File", "read", file_doc, throw=True)
	name = (file_doc.file_name or "").lower()
	if not name.endswith(_ALLOWED_EXT[fmt]):
		frappe.throw(_("Expected a {0} file.").format(fmt.upper()))
	content = file_doc.get_content()
	if isinstance(content, str):
		content = content.encode("utf-8")
	if len(content) > dataset_io.MAX_BYTES:
		frappe.throw(_("File exceeds 5 MB limit"))
	return content.decode("utf-8-sig")


@frappe.whitelist(methods=["POST"])
def import_dataset(
	dataset: str,
	fmt: str = "json",
	content: str | None = None,
	file_url: str | None = None,
	mode: str = "upsert",
	dry_run: int | str | bool = 1,
) -> dict:
	"""Import cases from inline ``content`` or an uploaded ``file_url``. Dry-run by default."""
	require_capability("evals.write")
	fmt = (fmt or "").lower()
	if fmt not in dataset_io.FORMATS:
		frappe.throw(_("fmt must be csv or json"))
	if not content and not file_url:
		frappe.throw(_("Provide content or file_url"))
	if not content:
		content = _read_file(file_url, fmt)
	dry = frappe.parse_json(dry_run) if isinstance(dry_run, str) else dry_run
	return dataset_io.import_cases(dataset, content, fmt, mode, dry_run=bool(dry))


@frappe.whitelist()
def export_dataset(dataset: str, fmt: str = "json") -> str:
	require_capability("evals.read")
	return dataset_io.export_cases(dataset, (fmt or "").lower())


@frappe.whitelist()
def validate_case(case: str | dict) -> dict:
	"""Validate one case payload without saving it."""
	require_capability("evals.read")
	data = frappe.parse_json(case) if isinstance(case, str) else case
	if not isinstance(data, dict):
		frappe.throw(_("case must be an object"))
	errors = dataset_io.validate_case_dict(data)
	return {"valid": not errors, "errors": errors}


@frappe.whitelist(methods=["POST"])
def promote_to_case(
	source_doctype: str, source_name: str, dataset: str, include_tools: int | str = 1, redact: int | str = 1
) -> dict:
	"""Promote an Agent Message (assistant reply) or Agent Run Feedback (thumbs-down) into a case.

	Idempotent: promoting the same source into the same dataset returns the existing case.
	"""
	from huf.ai.evals import promote

	require_capability("evals.write")
	flag_tools = bool(frappe.parse_json(include_tools) if isinstance(include_tools, str) else include_tools)
	flag_redact = bool(frappe.parse_json(redact) if isinstance(redact, str) else redact)
	if source_doctype == "Agent Message":
		return promote.promote_message_to_case(
			source_name, dataset, include_tools=flag_tools, redact=flag_redact
		)
	if source_doctype == "Agent Run Feedback":
		return promote.promote_feedback_to_case(
			source_name, dataset, include_tools=flag_tools, redact=flag_redact
		)
	frappe.throw(_("source_doctype must be Agent Message or Agent Run Feedback"))


# --------------------------------------------------------------------------- CI / scheduled triggers

EVAL_RUN_SCOPE = "evals:run"
RUN_RATE_LIMIT_PER_MIN = 10


def _api_key_context():
	"""Resolve an ``X-Huf-Api-Key`` caller, or None when the request carries no valid key."""
	from huf.api.v1.auth import _resolve_api_key

	return _resolve_api_key(frappe.request)


def _verify_ci_credentials(agent: str | None = None) -> str:
	"""Authenticate a CI caller: an API key with ``evals:run`` (and agent access), or a logged-in session."""
	require_evals_enabled()
	ctx = _api_key_context()
	if ctx is None:
		if frappe.session.user == "Guest":
			frappe.throw(_("Authentication required."), frappe.PermissionError)
		return frappe.session.user
	if EVAL_RUN_SCOPE not in (ctx.credential_scopes or []):
		frappe.throw(_("This API key does not have the {0} scope.").format(EVAL_RUN_SCOPE), frappe.PermissionError)
	restriction = ctx.credential_agent_restriction or {}
	if agent and restriction.get("mode") == "selected" and agent not in (restriction.get("agents") or []):
		frappe.throw(_("This API key is not permitted to use agent {0}.").format(agent), frappe.PermissionError)
	return ctx.user


def _check_run_rate_limit(user: str) -> None:
	"""Per-user cap on run starts (mirrors the draft-test limiter): RUN_RATE_LIMIT_PER_MIN per minute."""
	key = frappe.cache.make_key(f"huf_eval_run_rl:{user}")
	if not frappe.cache.get(key):
		frappe.cache.setex(key, 60, 0)
	if frappe.cache.incrby(key, 1) > RUN_RATE_LIMIT_PER_MIN:
		frappe.throw(_("Too many evaluation runs. Please wait a minute."), frappe.ValidationError)


@frappe.whitelist(methods=["POST"], allow_guest=True)
def run_evaluation(
	dataset: str,
	agent: str,
	variant: str | dict | None = None,
	cost_budget_usd: float | str | None = None,
	wait: int | str | bool = 0,
	baseline_run: str | None = None,
) -> dict:
	"""Start an evaluation run from CI (``X-Huf-Api-Key`` with ``evals:run``) or a session.

	Returns ``{"run": name, "status": "Queued"}``. Poll ``get_evaluation_status`` for the verdict. A cost
	budget is mandatory (0 < budget <= the schedule maximum).
	"""
	from huf.huf.doctype.evaluation_schedule.evaluation_schedule import MAX_COST_BUDGET_USD

	user = _verify_ci_credentials(agent)
	if not has_capability(user, "evals.write"):
		frappe.throw(_("You do not have the {0} capability.").format("evals.write"), frappe.PermissionError)
	wait_flag = frappe.parse_json(wait) if isinstance(wait, str) else wait
	if wait_flag:
		frappe.throw(_("wait is not supported; poll get_evaluation_status instead."))
	budget = flt(cost_budget_usd)
	if budget <= 0 or budget > MAX_COST_BUDGET_USD:
		frappe.throw(_("cost_budget_usd must be greater than 0 and at most {0}.").format(MAX_COST_BUDGET_USD))
	_check_run_rate_limit(user)

	from huf.ai.evals import runner

	original = frappe.session.user
	frappe.set_user(user)
	try:
		run = runner.start_run(
			dataset,
			agent,
			config_variant=variant,
			trigger="ci",
			cost_budget_usd=budget,
			baseline_run=baseline_run or None,
		)
	finally:
		frappe.set_user(original)
	return {"run": run, "status": "Queued"}


@frappe.whitelist(allow_guest=True)
def get_evaluation_status(run: str) -> dict:
	"""Exit-code friendly verdict: ``{passed, regressions, regressed, summary, status, run}``."""
	from huf.ai.evals.scheduler import summarize_run

	agent = frappe.db.get_value("Evaluation Run", run, "agent")
	user = _verify_ci_credentials(agent)
	if frappe.db.exists("Evaluation Run", run) and not frappe.has_permission("Evaluation Run", "read", run, user=user):
		frappe.throw(_("You do not have access to this evaluation run."), frappe.PermissionError)
	original = frappe.session.user
	frappe.set_user(user)
	try:
		return summarize_run(run)
	finally:
		frappe.set_user(original)
