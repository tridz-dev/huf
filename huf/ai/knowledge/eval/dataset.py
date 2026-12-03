# ruff: noqa: TRY003
"""Dataset loading/validation for retrieval evaluation (no frappe dependency)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


class DatasetError(ValueError):
	pass


@dataclass
class EvalCase:
	query: str
	expected_inputs: list[str] = field(default_factory=list)
	expected_passages: list[str] = field(default_factory=list)
	expected_answer: str | None = None
	as_user: str | None = None
	expect_denied: bool = False
	filters: dict[str, Any] | None = None

	@property
	def total_expected(self) -> int:
		return len(self.expected_inputs) + len(self.expected_passages)

	@property
	def is_negative(self) -> bool:
		"""Denied or abstain case: the right outcome is no results."""
		return self.expect_denied or self.total_expected == 0


def parse_case(obj: dict, where: str = "case") -> EvalCase:
	if not isinstance(obj, dict):
		raise DatasetError(f"{where}: must be an object")
	query = obj.get("query")
	if not isinstance(query, str) or not query.strip():
		raise DatasetError(f"{where}: 'query' must be a non-empty string")
	lists = {}
	for key in ("expected_inputs", "expected_passages"):
		val = obj.get(key) or []
		if not isinstance(val, list) or not all(isinstance(v, str) and v for v in val):
			raise DatasetError(f"{where}: '{key}' must be a list of non-empty strings")
		lists[key] = val
	for pat in lists["expected_passages"]:
		if pat.startswith("re:"):
			try:
				re.compile(pat[3:])
			except re.error as e:
				raise DatasetError(f"{where}: invalid regex {pat!r}: {e}") from e
	filters = obj.get("filters")
	if filters is not None and not isinstance(filters, dict):
		raise DatasetError(f"{where}: 'filters' must be an object")
	return EvalCase(
		query=query,
		expected_inputs=lists["expected_inputs"],
		expected_passages=lists["expected_passages"],
		expected_answer=obj.get("expected_answer"),
		as_user=obj.get("as_user"),
		expect_denied=bool(obj.get("expect_denied", False)),
		filters=filters,
	)


def parse_jsonl(text: str) -> list[EvalCase]:
	cases = []
	for n, line in enumerate(text.splitlines(), start=1):
		line = line.strip()
		if not line or line.startswith("#"):
			continue
		try:
			obj = json.loads(line)
		except json.JSONDecodeError as e:
			raise DatasetError(f"line {n}: invalid JSON: {e}") from e
		cases.append(parse_case(obj, f"line {n}"))
	if not cases:
		raise DatasetError("dataset is empty")
	return cases


def load_jsonl(path: str) -> list[EvalCase]:
	with open(path, encoding="utf-8") as fh:
		return parse_jsonl(fh.read())
