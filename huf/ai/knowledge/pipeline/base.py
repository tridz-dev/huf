"""Stage contract: PipelineDoc, Stage ABC and config-schema validation.

Pure module (no frappe import) so it is unit-testable without a bench.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

PHASES = ("extract", "preprocess", "chunk", "enrich")
ERROR_POLICIES = ("fail", "skip", "warn")

_TYPES = {
	"string": str,
	"integer": int,
	"number": (int, float),
	"boolean": bool,
	"object": dict,
	"array": list,
}


class StageError(Exception):
	"""A stage failed under the ``fail`` policy (or its config was invalid)."""

	def __init__(self, message: str, stage: str | None = None, trace: list | None = None):
		super().__init__(message)
		self.stage = stage
		self.trace = trace or []


@dataclass
class PipelineChunk:
	text: str
	chunk_index: int
	char_start: int
	char_end: int
	metadata: dict = field(default_factory=dict)


@dataclass
class PipelineDoc:
	"""Mutable document state passed through the stages."""

	text: str | None = None
	title: str | None = None
	pages: list = field(default_factory=list)
	metadata: dict = field(default_factory=dict)
	images: list = field(default_factory=list)
	chunks: list[PipelineChunk] = field(default_factory=list)
	parents: list = field(default_factory=list)  # Parent-Child strategy: ParentChunk rows
	character_count: int = 0
	trace: list[dict] = field(default_factory=list)


@dataclass
class StageContext:
	"""Read-only-ish context handed to ``Stage.apply``."""

	source: Any = None
	input_doc: Any = None
	chunk_size: int = 512
	chunk_overlap: int = 50


class Stage(ABC):
	"""Base class for an ingestion stage.

	Subclasses set ``name``, ``phase`` (one of PHASES), ``version`` (bump when
	behaviour changes: it feeds the pipeline hash) and optionally
	``config_schema``: ``{key: {"type", "default", "required", "enum"}}``.
	"""

	name: str = ""
	phase: str = ""
	version: str = "1"
	config_schema: dict = {}

	@abstractmethod
	def apply(self, doc: PipelineDoc, ctx: StageContext, config: dict) -> None:
		"""Mutate ``doc`` in place."""


def validate_config(schema: dict | None, config: Any) -> dict:
	"""Validate ``config`` against a minimal schema and return it with defaults.

	Unknown keys, wrong types, missing required keys and enum violations raise
	``ValueError``. Config is data only; nothing from it is ever executed.
	"""
	schema = schema or {}
	if config is None:
		config = {}
	if not isinstance(config, dict):
		raise ValueError("stage config must be a JSON object")
	unknown = sorted(set(config) - set(schema))
	if unknown:
		raise ValueError(f"unknown config keys: {', '.join(unknown)}")
	out = {}
	for key, spec in schema.items():
		if key in config:
			value = config[key]
			expected = _TYPES.get(spec.get("type", "string"))
			if expected is None:
				raise ValueError(f"schema for {key} has unknown type {spec.get('type')!r}")
			is_bool_for_num = isinstance(value, bool) and spec.get("type") in ("integer", "number")
			if is_bool_for_num or not isinstance(value, expected):
				raise ValueError(f"config {key} must be of type {spec.get('type', 'string')}")
			if "enum" in spec and value not in spec["enum"]:
				raise ValueError(f"config {key} must be one of {spec['enum']}")
			out[key] = value
		elif "default" in spec:
			out[key] = spec["default"]
		elif spec.get("required"):
			raise ValueError(f"missing required config key: {key}")
	return out
