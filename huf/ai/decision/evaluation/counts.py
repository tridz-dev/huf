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
