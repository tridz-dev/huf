"""Persist embedding usage (tokens, estimated cost) on the Knowledge Source after indexing."""

import frappe

from .embedding_usage import pop_usage


def record_embedding_usage(source_name: str, usage: dict | None = None) -> dict[str, float]:
	"""Add the usage gathered since the last reset to the source's running totals (atomic)."""
	usage = usage if usage is not None else pop_usage()
	if usage["tokens"] <= 0:
		return usage
	# Atomic increment: bulk imports index several inputs of one source concurrently.
	frappe.db.sql(
		"""
		UPDATE `tabKnowledge Source`
		SET embedding_tokens = IFNULL(embedding_tokens, 0) + %s,
			embedding_cost = IFNULL(embedding_cost, 0) + %s
		WHERE name = %s
		""",
		(int(usage["tokens"]), float(usage["cost"]), source_name),
	)
	return usage
