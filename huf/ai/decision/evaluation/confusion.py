"""Confusion matrices and per-label precision / recall / F1."""

from __future__ import annotations

from typing import Iterable

from huf.ai.decision.evaluation.summary_stats import rate

NONE_LABEL = "__none__"
# Abstention column of the confusion matrix: the call gave no decision for the question.
ABSTAIN_LABEL = "__undecided__"


def confusion_matrix(pairs: Iterable[tuple[str, str]]) -> dict[str, dict[str, int]]:
	"""``{expected: {actual: count}}``; abstained or errored predictions use ``NONE_LABEL``."""
	matrix: dict[str, dict[str, int]] = {}
	for expected, actual in pairs:
		row = matrix.setdefault(expected, {})
		row[actual] = row.get(actual, 0) + 1
	return matrix


def precision_recall_f1(matrix: dict[str, dict[str, int]]) -> dict[str, dict]:
	"""Per-label precision, recall, F1 and support. Precision is ``None`` for a label that was
	never predicted; recall and F1 are ``None``/0 for labels with no support/precision."""
	labels = set(matrix)
	for row in matrix.values():
		labels.update(row)
	labels.discard(NONE_LABEL)
	labels.discard(ABSTAIN_LABEL)
	out: dict[str, dict] = {}
	for label in sorted(labels):
		true_positive = matrix.get(label, {}).get(label, 0)
		support = sum(matrix.get(label, {}).values())
		predicted = sum(row.get(label, 0) for row in matrix.values())
		precision = rate(true_positive, predicted)
		recall = rate(true_positive, support)
		if precision is None or recall is None or (precision + recall) == 0:
			f1 = 0.0 if support else None
		else:
			f1 = 2 * precision * recall / (precision + recall)
		out[label] = {"precision": precision, "recall": recall, "f1": f1, "support": support}
	return out


def macro_f1(matrix: dict[str, dict[str, int]]) -> float | None:
	"""Mean F1 over labels that have support."""
	scores = [item["f1"] for item in precision_recall_f1(matrix).values() if item["support"] and item["f1"] is not None]
	if not scores:
		return None
	return sum(scores) / len(scores)
