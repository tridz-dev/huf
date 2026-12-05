"""Pure translation between canonical System One JSON and the OpenAI ``/v1/decisions`` wire.

Field names follow https://developers.openai.com/api/docs/guides/decisions (checked 2026-12-05;
see workspace/Research/decision-swarm/WIRE-VERIFICATION.md). Confirmed there: request
``model``/``input``/``questions``; per question ``type`` (``predicate | choice | score``),
``name``, ``instructions``; ``choices`` as ``{value, description}``; ``levels`` as
``{label, description}``; response ``answers`` with ``type`` and ``name`` echoed, ``probability``
(predicate), ``choice`` + ``probabilities`` (``[{value, probability}]``) + ``confidence``
(choice), ``score`` + ``probabilities`` (``[{value, label, probability}]``) + ``confidence``
(score), and ``usage.input_tokens``.

VERIFY (constants marked below are not in OpenAI's page): the ``box`` question type (OpenAI
lists three types; only the LiteLLM page lists ``box``) and ``usage.output_tokens``.
``box`` has no counterpart in Huf's own question kinds; it is translated both ways so a
passthrough caller keeps working, but backends never send it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.decision.transports.base import TransportProtocolError

# --- wire field names (single place to correct) ---
F_INPUT = "input"
F_QUESTIONS = "questions"
F_Q_NAME = "name"
F_Q_TYPE = "type"
F_Q_INSTRUCTIONS = "instructions"
F_Q_CHOICES = "choices"
F_Q_LEVELS = "levels"
F_C_VALUE = "value"  # choice option: {value, description}
F_L_LABEL = "label"  # score level: {label, description}
F_ANSWERS = "answers"
F_A_PROBABILITY = "probability"  # predicate answer
F_A_CHOICE = "choice"
F_A_SCORE = "score"
F_A_PROBABILITIES = "probabilities"  # choice/score: [{value, probability}]
F_A_BOX = "box"  # VERIFY: not in the OpenAI page

#: System One question type -> OpenAI decision question type.
_TO_OPENAI = {"noul": "predicate", "choice": "choice", "score": "score", "box": "box"}
_FROM_OPENAI = {value: key for key, value in _TO_OPENAI.items()}


def systemone_question_types() -> frozenset[str]:
	return frozenset(_TO_OPENAI)


def systemone_to_openai(payload: Mapping[str, Any]) -> dict[str, Any]:
	"""System One ``{model, state, questions: {id: q}}`` -> OpenAI ``{model, input, questions: [..]}``."""
	questions = []
	for qid, question in (payload.get("questions") or {}).items():
		qtype = question.get("type")
		if qtype not in _TO_OPENAI:
			raise TransportProtocolError(f"Unsupported question type {qtype!r}")
		out: dict[str, Any] = {F_Q_NAME: qid, F_Q_TYPE: _TO_OPENAI[qtype]}
		if question.get("instructions") is not None:
			out[F_Q_INSTRUCTIONS] = question["instructions"]
		criteria = question.get("criteria")
		if qtype == "choice":
			out[F_Q_CHOICES] = [{F_C_VALUE: key, "description": desc} for key, desc in (criteria or {}).items()]
		elif qtype == "score":
			out[F_Q_LEVELS] = [{F_L_LABEL: str(i), "description": desc} for i, desc in enumerate(criteria or [])]
		questions.append(out)
	return {"model": payload.get("model"), F_INPUT: payload.get("state", ""), F_QUESTIONS: questions}


def openai_to_systemone(body: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
	"""OpenAI decisions response -> System One ``{answers: {id: ..}, usage}``.

	Raises:
		TransportProtocolError: missing answers, unknown question name or type mismatch.
	"""
	raw_answers = body.get(F_ANSWERS)
	if not isinstance(raw_answers, list) or not raw_answers:
		raise TransportProtocolError("response has no answers list")
	asked = {qid: q.get("type") for qid, q in (payload.get("questions") or {}).items()}
	answers: dict[str, Any] = {}
	for item in raw_answers:
		if not isinstance(item, Mapping):
			raise TransportProtocolError("answer is not an object")
		name = item.get(F_Q_NAME)
		if name not in asked:
			raise TransportProtocolError("answer for unknown question")
		stype = _FROM_OPENAI.get(item.get(F_Q_TYPE))
		if stype is None or stype != asked[name]:
			raise TransportProtocolError("answer type does not match question")
		try:
			answers[name] = _answer(stype, item)
		except (KeyError, TypeError, ValueError) as exc:
			raise TransportProtocolError("malformed answer value") from exc
	missing = set(asked) - set(answers)
	if missing:
		raise TransportProtocolError("response is missing answers")
	usage = body.get("usage") or {}
	return {
		"answers": answers,
		"usage": {
			"input_tokens": usage.get("input_tokens"),
			"output_tokens": usage.get("output_tokens")  # VERIFY: output_tokens not documented,
		},
	}


def _answer(stype: str, item: Mapping[str, Any]) -> dict[str, Any]:
	if stype == "noul":
		out: dict[str, Any] = {"noul": float(item[F_A_PROBABILITY])}
	elif stype == "choice":
		out = {"choice": str(item[F_A_CHOICE])}
	elif stype == "score":
		out = {"score": float(item[F_A_SCORE])}
	else:
		out = {"box": item[F_A_BOX]}
	if item.get("confidence") is not None:
		out["confidence"] = item["confidence"]
	probs = item.get(F_A_PROBABILITIES)
	if isinstance(probs, list):
		out["probabilities"] = {str(p["value"]): float(p["probability"]) for p in probs}
	return out
