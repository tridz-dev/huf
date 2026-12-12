"""Per-question and per-case answer states: the one place decided / undecided / errored is defined."""

from __future__ import annotations


def question_state(item: dict, row: dict) -> str:
	"""How one case answered one question: ``decided``, ``undecided`` or ``errored``.

	The three are exclusive and exhaustive, so for any scope ``decided + undecided + errored == n``.
	``errored`` is a call that failed (no answer exists). ``undecided`` is a call that gave no
	decision: the case abstained or fell back as a whole, or this question's answer sits inside the
	undecided band. Everything else is ``decided``."""
	outcome = item.get("outcome") or "answered"
	if outcome == "error":
		return "errored"
	if outcome == "abstained" or row.get("abstained"):
		return "undecided"
	return "decided"


def case_state(item: dict) -> str:
	"""How one case answered overall: ``errored``, ``undecided`` (the call abstained, or any of its
	questions is undecided) or ``answered`` (every question decided). Exclusive and exhaustive."""
	states = {question_state(item, row) for row in (item.get("per_question") or {}).values()}
	outcome = item.get("outcome") or "answered"
	if outcome == "error" or "errored" in states:
		return "errored"
	if outcome == "abstained" or "undecided" in states:
		return "undecided"
	return "answered"


#: Outcome a result is given when recompute cannot rebuild it from its Decision Call.
NOT_RECOMPUTABLE = "not_recomputable"


def failure_kind(item: dict) -> str | None:
	"""Why a case counts as a failure: ``error``, ``undecided``, ``wrong`` or ``None`` (not a failure).

	Precedence is fixed and shared with the metrics: an errored call is ``error``; a call that
	abstained or left any question undecided is ALWAYS ``undecided`` (never ``wrong``, whatever
	the expected value); a fully decided case that is not correct is ``wrong``. Results that
	could not be recomputed are excluded (``None``). So the number of ``undecided`` failures equals
	``n_abstained`` in the metrics."""
	if item.get("outcome") == NOT_RECOMPUTABLE:
		return None
	state = case_state(item)
	if state == "errored":
		return "error"
	if state == "undecided":
		return "undecided"
	return None if item.get("correct") else "wrong"
