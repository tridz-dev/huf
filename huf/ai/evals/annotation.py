"""Corrected-answer annotation workflow with approval and provenance.

State machine on ``Agent Run Feedback.review_status``::

    (none) -> Pending Approval -> Approved -> Applied -> Withdrawn
                      \\-> Rejected  (also reachable from Approved)

Nothing reaches memory, knowledge, an eval dataset or the approved-response
store until a ``Huf Reviewer`` (distinct from the submitter) approves, and an
application is reversible via ``withdraw``. ``Approved Response`` rows are stored
only; no runtime step consumes them yet.
"""

import frappe
from frappe import _

from huf.ai.evals import dataset_io, promote
from huf.ai.evals.flags import require_evals_enabled
from huf.permissions import SYSTEM_MANAGER, has_capability

REVIEWER_ROLE = "Huf Reviewer"
DOCTYPE = "Agent Run Feedback"
DISPOSITIONS = ("Feedback-only", "Knowledge", "Memory", "Eval Case", "Approved Response")
CORRECTIONS_SOURCE = "Corrections"
MAX_ANSWER_CHARS = 20000
DEFAULT_RATE_LIMIT_PER_HOUR = 20

PENDING, APPROVED, REJECTED, APPLIED, WITHDRAWN = (
	"Pending Approval",
	"Approved",
	"Rejected",
	"Applied",
	"Withdrawn",
)


def allowed_dispositions() -> tuple[str, ...]:
	"""Site-wide allowlist (``huf_annotation_dispositions`` in site config); default all."""
	conf = frappe.conf.get("huf_annotation_dispositions")
	if not conf:
		return DISPOSITIONS
	return tuple(d for d in DISPOSITIONS if d in conf)


def _rate_limit() -> int:
	return int(frappe.conf.get("huf_annotation_rate_limit_per_hour") or DEFAULT_RATE_LIMIT_PER_HOUR)


def _is_reviewer(user: str) -> bool:
	roles = frappe.get_roles(user)
	return REVIEWER_ROLE in roles or SYSTEM_MANAGER in roles


def _require_reviewer() -> str:
	user = frappe.session.user
	if not _is_reviewer(user):
		frappe.throw(_("Only a Huf Reviewer can do this."), frappe.PermissionError)
	return user


def _load(feedback):
	return feedback if not isinstance(feedback, str) else frappe.get_doc(DOCTYPE, feedback)


def _prov(doc) -> dict:
	return frappe.parse_json(doc.provenance_json) if doc.provenance_json else {}


def _log(doc, event: str, **extra) -> None:
	"""Append an audit event to the provenance chain (caller saves)."""
	prov = _prov(doc)
	prov.setdefault("events", []).append(
		{"event": event, "by": frappe.session.user, "at": frappe.utils.now_datetime().isoformat(), **extra}
	)
	doc.provenance_json = frappe.as_json(prov)


def _save(doc) -> None:
	doc.flags.ignore_permissions = True
	doc.flags.annotation_workflow = True
	doc.save()


def _check_rate_limit(user: str) -> None:
	since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-1)
	count = frappe.db.count(DOCTYPE, {"submitted_by": user, "submitted_at": [">=", since]})
	if count >= _rate_limit():
		frappe.throw(_("Too many corrections submitted; try again later."), frappe.RateLimitExceededError)


def _can_correct(row, user: str) -> bool:
	return (
		row.owner == user
		or SYSTEM_MANAGER in frappe.get_roles(user)
		or has_capability(user, "agent.view_all")
	)


def submit_correction(feedback, corrected_answer: str, disposition: str = "Feedback-only") -> dict:
	"""Attach a corrected answer to a feedback row and queue it for approval."""
	require_evals_enabled()
	row = _load(feedback)
	user = frappe.session.user
	if not _can_correct(row, user):
		frappe.throw(_("You cannot correct this feedback."), frappe.PermissionError)
	answer = (corrected_answer or "").strip()
	if not answer:
		frappe.throw(_("A corrected answer is required."))
	if len(answer) > MAX_ANSWER_CHARS:
		frappe.throw(_("Corrected answer is too long."))
	if disposition not in DISPOSITIONS:
		frappe.throw(_("Unknown disposition {0}.").format(disposition))
	if disposition not in allowed_dispositions():
		frappe.throw(_("Disposition {0} is not enabled on this site.").format(disposition), frappe.PermissionError)
	if row.review_status in (PENDING, APPROVED, APPLIED):
		frappe.throw(_("This correction is already {0}.").format(row.review_status))
	_check_rate_limit(user)

	if not row.agent_run and row.agent_message:
		row.agent_run = frappe.db.get_value("Agent Message", row.agent_message, "agent_run")
	row.corrected_answer = answer
	row.disposition = disposition
	row.review_status = PENDING
	row.submitted_by = user
	row.submitted_at = frappe.utils.now_datetime()
	row.reviewed_by = None
	row.reviewed_at = None
	_log(row, "submitted", disposition=disposition)
	_save(row)
	return {"name": row.name, "review_status": row.review_status}


def approve(feedback, comment: str | None = None) -> dict:
	"""Reviewer approval. The approver must differ from the submitter."""
	require_evals_enabled()
	user = _require_reviewer()
	row = _load(feedback)
	if row.review_status != PENDING:
		frappe.throw(_("Only corrections pending approval can be approved."))
	if row.submitted_by == user:
		frappe.throw(_("A correction cannot be approved by its submitter."), frappe.PermissionError)
	row.review_status = APPROVED
	row.reviewed_by = user
	row.reviewed_at = frappe.utils.now_datetime()
	_log(row, "approved", comment=comment)
	_save(row)
	return {"name": row.name, "review_status": row.review_status}


def reject(feedback, reason: str | None = None) -> dict:
	require_evals_enabled()
	user = _require_reviewer()
	row = _load(feedback)
	if row.review_status not in (PENDING, APPROVED):
		frappe.throw(_("Only pending or approved corrections can be rejected."))
	row.review_status = REJECTED
	row.reviewed_by = user
	row.reviewed_at = frappe.utils.now_datetime()
	_log(row, "rejected", reason=reason)
	_save(row)
	return {"name": row.name, "review_status": row.review_status}


def _question_for(row) -> str:
	if not row.agent_message:
		return ""
	message = frappe.get_doc("Agent Message", row.agent_message)
	context = promote._context_messages(message, redact=True)
	return promote._last_user_turn(context)


def _apply_eval_case(row, dataset: str | None) -> tuple[str, str]:
	if not dataset:
		frappe.throw(_("Dataset is required for the Eval Case disposition."))
	if not row.agent_message:
		frappe.throw(_("Feedback has no linked message."))
	dataset_io._check_dataset_write(dataset)
	message = frappe.get_doc("Agent Message", row.agent_message)
	existing = promote._existing_case(dataset, promote.ORIGIN_MESSAGE, message.name)
	if existing:
		frappe.throw(_("Dataset already has a case for this message: {0}").format(existing))
	context = promote._context_messages(message, redact=True)
	expected, _changed = promote.redact_text(row.corrected_answer)
	case = promote._insert_case(
		dataset,
		case_id=f"fix-{row.name.lower()}"[:128],
		origin="Feedback",
		origin_doctype=promote.ORIGIN_MESSAGE,
		origin_name=message.name,
		context=context,
		expected_output=expected,
		tools=[],
		provenance={
			"feedback": row.name,
			"run": row.agent_run,
			"message": message.name,
			"submitted_by": row.submitted_by,
			"approved_by": row.reviewed_by,
			"expected_output_status": "reviewed",
			"needs_review": False,
		},
		tags=["feedback", "corrected"],
	)
	return "Evaluation Case", case


def _apply_memory(row) -> tuple[str, str]:
	if not row.agent:
		frappe.throw(_("Feedback has no agent; cannot scope memory."))
	doc = frappe.get_doc(
		{
			"doctype": "Memory Record",
			"title": (row.corrected_answer or "")[:120],
			"record_type": "Fact",
			"status": "Active",
			"scope_type": "Agent",
			"scope_key": row.agent,
			"agent": row.agent,
			"visibility": "Shared with Agent",
			"summary_text": row.corrected_answer,
			"source_type": "Manual",
			"run": row.agent_run,
			"source_message": row.agent_message,
			"metadata_json": frappe.as_json(
				{"source": "feedback", "feedback": row.name, "approved_by": row.reviewed_by}
			),
		}
	)
	doc.insert(ignore_permissions=True)
	return "Memory Record", doc.name


def _apply_knowledge(row, knowledge_source: str | None) -> tuple[str, str]:
	source = knowledge_source or frappe.db.get_value(
		"Knowledge Source", {"source_name": CORRECTIONS_SOURCE}, "name"
	)
	if not source or not frappe.db.exists("Knowledge Source", source):
		frappe.throw(_("No Corrections knowledge source exists; create one named {0}.").format(CORRECTIONS_SOURCE))
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Input",
			"knowledge_source": source,
			"input_type": "Text",
			"title": f"Correction {row.name}",
			"text": row.corrected_answer,
			"external_key": f"feedback:{row.name}",
		}
	)
	doc.insert(ignore_permissions=True)
	return "Knowledge Input", doc.name


def _apply_approved_response(row) -> tuple[str, str]:
	if not row.agent:
		frappe.throw(_("Feedback has no agent."))
	question = _question_for(row)
	if not question:
		frappe.throw(_("Could not determine the question for this correction."))
	doc = frappe.get_doc(
		{
			"doctype": "Approved Response",
			"agent": row.agent,
			"question": question,
			"answer": row.corrected_answer,
			"approved_by": row.reviewed_by,
			"source_feedback": row.name,
		}
	)
	doc.insert(ignore_permissions=True)
	return "Approved Response", doc.name


def apply(feedback, dataset: str | None = None, knowledge_source: str | None = None) -> dict:
	"""Apply an approved correction to its disposition target. Idempotent."""
	require_evals_enabled()
	_require_reviewer()
	row = _load(feedback)
	if row.review_status == APPLIED:
		return {"name": row.name, "ref_doctype": row.applied_ref_doctype, "ref_name": row.applied_ref_name}
	if row.review_status != APPROVED:
		frappe.throw(_("Only approved corrections can be applied."))
	disposition = row.disposition
	if disposition not in allowed_dispositions():
		frappe.throw(_("Disposition {0} is not enabled on this site.").format(disposition), frappe.PermissionError)

	if disposition == "Eval Case":
		ref = _apply_eval_case(row, dataset)
	elif disposition == "Memory":
		ref = _apply_memory(row)
	elif disposition == "Knowledge":
		ref = _apply_knowledge(row, knowledge_source)
	elif disposition == "Approved Response":
		ref = _apply_approved_response(row)
	else:
		ref = (None, None)

	row.review_status = APPLIED
	row.applied_ref_doctype, row.applied_ref_name = ref
	_log(row, "applied", ref_doctype=ref[0], ref_name=ref[1])
	_save(row)
	return {"name": row.name, "ref_doctype": ref[0], "ref_name": ref[1]}


def withdraw(feedback, reason: str | None = None) -> dict:
	"""Reverse an applied correction: disable/retire the created artifact."""
	require_evals_enabled()
	_require_reviewer()
	row = _load(feedback)
	if row.review_status != APPLIED:
		frappe.throw(_("Only applied corrections can be withdrawn."))
	dt, name = row.applied_ref_doctype, row.applied_ref_name
	if dt and name and frappe.db.exists(dt, name):
		if dt == "Evaluation Case":
			frappe.db.set_value(dt, name, "enabled", 0)
		elif dt == "Memory Record":
			frappe.db.set_value(dt, name, "status", "Archived")
		elif dt == "Approved Response":
			frappe.db.set_value(dt, name, "status", "Withdrawn")
		elif dt == "Knowledge Input":
			frappe.db.set_value(dt, name, {"status": "Skipped", "skip_reason": "Quarantined"})
	row.review_status = WITHDRAWN
	_log(row, "withdrawn", reason=reason, ref_doctype=dt, ref_name=name)
	_save(row)
	return {"name": row.name, "review_status": row.review_status}


@frappe.whitelist(methods=["POST"])
def submit_correction_api(feedback: str, corrected_answer: str, disposition: str = "Feedback-only"):
	return submit_correction(feedback, corrected_answer, disposition)


@frappe.whitelist(methods=["POST"])
def approve_api(feedback: str, comment: str | None = None):
	return approve(feedback, comment)


@frappe.whitelist(methods=["POST"])
def reject_api(feedback: str, reason: str | None = None):
	return reject(feedback, reason)


@frappe.whitelist(methods=["POST"])
def apply_api(feedback: str, dataset: str | None = None, knowledge_source: str | None = None):
	return apply(feedback, dataset, knowledge_source)


@frappe.whitelist(methods=["POST"])
def withdraw_api(feedback: str, reason: str | None = None):
	return withdraw(feedback, reason)
