"""Compatibility endpoints: OpenAI Decisions (`/v1/decisions`) and System One (`/v1/systemone`).

Mounted at `/huf/api/v1/compat/openai/decisions` and `/huf/api/v1/compat/systemone`. Both
translate the vendor request into an ad-hoc internal policy pinned to the named deployment
(`model` = deployment key), run it through the normal runtime and translate the answers back.
They are ad-hoc, so they need `decisions:run` AND `decisions:admin`, and they ship behind
`Agent Settings.decision_compat_api_enabled` (default off).

Shapes: the System One request/response follows the repo's own captured fixtures
(`state` + `questions` map of `noul|choice|score`). The OpenAI Decisions field names beyond
`model`, `input`, `questions[].type` (predicate|choice|score|box) and an `answers` list are
UNVERIFIED against vendor docs (see litellm-verification.md); `box` is rejected as unsupported.
"""

from __future__ import annotations

import frappe

from huf.ai.decision.api import run as run_api
from huf.ai.decision.types import CandidateSource, Option
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import decisions as rest
from huf.api.v1.errors import NotFoundError

MAX_QUESTIONS = 20


def _require_compat(context: RequestContext) -> dict:
	rest.authorize(context, "decisions:run")
	if not rest.has_admin(context):
		raise rest.ScopeMissingError("Compatibility routes need the 'decisions:admin' scope and capability.")
	if not rest.agent_setting("decision_compat_api_enabled"):
		raise NotFoundError("The decision compatibility API is not enabled.")
	rest.require_runtime_enabled()
	body = rest.request_body()
	model = body.get("model")
	if not isinstance(model, str) or not model:
		raise rest.InvalidRequestError("model must be a deployment key.")
	return body


def _options(raw, field: str, indexed: bool = False) -> list[dict]:
	if isinstance(raw, dict):
		return [{"id": str(k), "description": str(v)} for k, v in raw.items()]
	if not isinstance(raw, list) or not raw:
		raise rest.InvalidRequestError(f"{field} needs a non-empty list of options.")
	out = []
	for index, item in enumerate(raw):
		if isinstance(item, dict) and item.get("id"):
			out.append({"id": str(item["id"]), "description": str(item.get("description", ""))})
		else:
			out.append({"id": str(index) if indexed else str(item), "description": str(item)})
	return out


def _internal_question(qid: str, kind: str, instructions, raw_options, label: str) -> dict:
	if not isinstance(instructions, str) or not instructions.strip():
		raise rest.InvalidRequestError(f"Question '{qid}' needs instructions.")
	question = {"id": qid, "kind": kind, "instructions": instructions}
	if kind == "select":
		question["options"] = _options(raw_options, label)
	elif kind == "score":
		question["options"] = _options(raw_options, label, indexed=True)
	else:
		question["positive_criteria"] = instructions
	return question


def _run(context: RequestContext, body: dict, questions: list[dict]) -> dict:
	if not 1 <= len(questions) <= MAX_QUESTIONS:
		raise rest.InvalidRequestError(f"Send between 1 and {MAX_QUESTIONS} questions.")
	deployment, decision_model = rest.resolve_deployment(body["model"])
	rest.enforce_rate_limit(context, None)
	try:
		result = run_api.run_for_caller(
			definition={"policy_id": "compat-adhoc", "questions": questions},
			decision_model=decision_model,
			state=body.get("state", body.get("input")),
			candidates=(),
			candidate_source=CandidateSource.POLICY_OPTIONS,
			pinned_deployment=deployment,
			surface="API",
			origin_type="API",
			include_raw=False,
			api_key=context.credential_id if context.auth_mode == AuthMode.API_KEY else None,
		)
	except (ValueError, TypeError) as exc:
		raise rest.InvalidRequestError(str(exc)) from exc
	except Exception as exc:
		if type(exc).__name__ == "DecisionError":
			raise rest.InvalidRequestError(str(exc)) from exc
		raise
	if result["status"] == "disabled":
		raise rest.DecisionRuntimeDisabledError()
	if result["status"] in rest.PROVIDER_FAILURES:
		raise rest.DeploymentUnavailableError(f"The decision failed with status '{result['status']}'.")
	return result


def _usage(result: dict) -> dict:
	usage = (result.get("response") or {}).get("usage") or {}
	return {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")}


# -- System One ------------------------------------------------------------------------------

_S1_KIND = {"noul": "judge", "choice": "select", "score": "score"}


def handle_systemone(context: RequestContext, **_params) -> dict:
	"""POST /compat/systemone: `{model, state, questions: {id: {type, instructions, criteria}}}`."""
	body = _require_compat(context)
	raw = body.get("questions")
	if set(body) - {"model", "state", "questions"} or not isinstance(raw, dict) or not raw:
		raise rest.InvalidRequestError("Send model, state and a non-empty questions map.")
	questions = []
	for qid, spec in raw.items():
		kind = _S1_KIND.get(spec.get("type")) if isinstance(spec, dict) else None
		if kind is None:
			raise rest.InvalidRequestError(f"Question '{qid}' has an unsupported type.")
		questions.append(_internal_question(str(qid), kind, spec.get("instructions"), spec.get("criteria"), str(qid)))
	result = _run(context, body, questions)
	answers = {}
	for qid, answer in ((result.get("response") or {}).get("answers") or {}).items():
		kind = answer["kind"]
		out = {"type": {"judge": "noul", "select": "choice", "score": "score"}[kind], "confidence": answer.get("confidence")}
		if kind == "judge":
			out["noul"] = answer["value"]
		elif kind == "select":
			out["choice"] = answer["value"]
			out["probabilities"] = answer.get("probabilities")
		else:
			out["score"] = int(answer["value"]) if str(answer["value"]).isdigit() else answer["value"]
			out["probabilities"] = answer.get("probabilities")
		answers[qid] = out
	return {"model": body["model"], "answers": answers, "usage": _usage(result), "decision_call": result["decision_call"]}


# -- OpenAI Decisions ------------------------------------------------------------------------

_OAI_KIND = {"predicate": "judge", "choice": "select", "score": "score"}


def handle_openai_decisions(context: RequestContext, **_params) -> dict:
	"""POST /compat/openai/decisions: `{model, input, questions: [{id?, type, question, options?}]}`."""
	body = _require_compat(context)
	raw = body.get("questions")
	if set(body) - {"model", "input", "questions"} or not isinstance(raw, list) or not raw:
		raise rest.InvalidRequestError("Send model, input and a non-empty questions list.")
	questions, types = [], {}
	for index, spec in enumerate(raw):
		if not isinstance(spec, dict) or spec.get("type") == "box":
			raise rest.InvalidRequestError(f"Question {index} has an unsupported type (box is not supported).")
		kind = _OAI_KIND.get(spec.get("type"))
		if kind is None:
			raise rest.InvalidRequestError(f"Question {index} has an unknown type.")
		qid = str(spec.get("id") or f"q{index}")
		types[qid] = spec["type"]
		text = spec.get("question") or spec.get("instructions")
		questions.append(_internal_question(qid, kind, text, spec.get("options"), qid))
	ids = [q["id"] for q in questions]
	if len(ids) != len(set(ids)):
		raise rest.InvalidRequestError("Question ids must be unique.")
	result = _run(context, body, questions)
	answers = []
	for qid in ids:
		answer = ((result.get("response") or {}).get("answers") or {}).get(qid)
		if answer:
			answers.append({
				"id": qid,
				"type": types[qid],
				"value": answer["value"],
				"confidence": answer.get("confidence"),
				"probabilities": answer.get("probabilities"),
			})
	return {"model": body["model"], "answers": answers, "usage": _usage(result), "decision_call": result["decision_call"]}
