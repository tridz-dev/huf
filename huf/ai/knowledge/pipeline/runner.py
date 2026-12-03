"""Pipeline runner: executes configured stages in phase order with error policy.

Flow: extract stages, default extractor (if no stage produced text), preprocess
stages, chunk stages, default chunker (if no stage produced chunks), enrich
stages. With an empty stage list this is exactly the legacy
extract -> chunk flow.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable

from .base import (
	ERROR_POLICIES,
	PHASES,
	PipelineChunk,
	PipelineDoc,
	StageContext,
	StageError,
	validate_config,
)
from .registry import get_stage_class


def _parse_config(raw) -> dict:
	if isinstance(raw, dict):
		return raw
	if not raw or not str(raw).strip():
		return {}
	value = json.loads(raw)
	if not isinstance(value, dict):
		raise ValueError("stage config must be a JSON object")
	return value


def resolve_stages(rows, only_enabled: bool = True) -> list[dict]:
	"""Turn child rows (objects or dicts) into ordered stage specs.

	Raises ``ValueError`` for unknown stages, phase mismatch, bad policy or
	config that does not satisfy the stage schema.
	"""
	specs = []
	ordered = sorted(rows or [], key=lambda r: int(_get(r, "idx") or 0))
	for row in ordered:
		enabled = bool(_get(row, "enabled", 1))
		if only_enabled and not enabled:
			continue
		name = _get(row, "stage")
		cls = get_stage_class(name)
		if cls is None:
			raise ValueError(f"Unknown pipeline stage: {name}")
		phase = _get(row, "phase") or cls.phase
		if phase != cls.phase:
			raise ValueError(f"Stage {name} runs in phase {cls.phase}, not {phase}")
		policy = _get(row, "on_error") or "fail"
		if policy not in ERROR_POLICIES:
			raise ValueError(f"Invalid error policy {policy!r} for stage {name}")
		config = validate_config(cls.config_schema, _parse_config(_get(row, "config")))
		specs.append(
			{"name": name, "phase": phase, "version": str(cls.version), "config": config, "on_error": policy, "cls": cls}
		)
	return specs


def _get(row, key, default=None):
	if isinstance(row, dict):
		return row.get(key, default)
	return getattr(row, key, default)


def compute_pipeline_hash(specs: list[dict], chunk_size=None, chunk_overlap=None, chunking=None) -> str:
	"""Stable hash of everything that changes how a document is processed."""
	payload = {
		"stages": [
			{k: s[k] for k in ("name", "phase", "version", "config", "on_error")} for s in specs
		],
		"chunk_size": chunk_size,
		"chunk_overlap": chunk_overlap,
	}
	if chunking:  # only for non-default strategies, so Sentence hashes are unchanged
		payload["chunking"] = chunking
	blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
	return hashlib.sha256(blob.encode()).hexdigest()[:32]


def chunking_signature(source) -> dict | None:
	"""Hash input for a non-default chunking strategy (None for Sentence)."""
	if _get(source, "chunking_strategy") != "Parent-Child":
		return None
	return {
		"strategy": "Parent-Child",
		"parent": int(_get(source, "parent_chunk_size") or 2048),
		"child": int(_get(source, "child_chunk_size") or 512),
	}


def source_pipeline_hash(source) -> str:
	specs = resolve_stages(_get(source, "pipeline_stages"))
	return compute_pipeline_hash(
		specs, _get(source, "chunk_size") or 512, _get(source, "chunk_overlap") or 50, chunking_signature(source)
	)


def is_stale(input_hash: str | None, source_hash: str | None) -> bool:
	"""Inputs without a recorded hash (processed before this feature) are not stale."""
	return bool(input_hash) and bool(source_hash) and input_hash != source_hash


def _run_stage(spec: dict, pdoc: PipelineDoc, ctx: StageContext) -> None:
	start = time.perf_counter()
	entry = {"stage": spec["name"], "phase": spec["phase"], "version": spec["version"], "status": "ok"}
	try:
		spec["cls"]().apply(pdoc, ctx, spec["config"])
	except Exception as exc:
		policy = spec["on_error"]
		entry["error"] = str(exc)[:300]
		entry["status"] = {"fail": "failed", "skip": "skipped", "warn": "warned"}[policy]
		entry["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
		pdoc.trace.append(entry)
		if policy == "fail":
			raise StageError(f"Stage {spec['name']} failed: {exc}", stage=spec["name"], trace=pdoc.trace) from exc
		return
	entry["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
	pdoc.trace.append(entry)


def _builtin(pdoc: PipelineDoc, name: str, phase: str, fn: Callable[[], None]) -> None:
	start = time.perf_counter()
	try:
		fn()
	except Exception as exc:
		pdoc.trace.append({"stage": name, "phase": phase, "status": "failed", "error": str(exc)[:300]})
		raise StageError(str(exc), stage=name, trace=pdoc.trace) from exc
	pdoc.trace.append(
		{"stage": name, "phase": phase, "status": "ok", "duration_ms": round((time.perf_counter() - start) * 1000, 2)}
	)


def run_pipeline(
	specs: list[dict],
	ctx: StageContext,
	extract_fn: Callable[[PipelineDoc], None],
	chunk_fn: Callable[[PipelineDoc], None],
) -> PipelineDoc:
	"""Run the pipeline. ``extract_fn`` / ``chunk_fn`` are the legacy defaults."""
	pdoc = PipelineDoc()
	by_phase = {p: [s for s in specs if s["phase"] == p] for p in PHASES}

	for spec in by_phase["extract"]:
		_run_stage(spec, pdoc, ctx)
	if pdoc.text is None:
		_builtin(pdoc, "builtin:extract", "extract", lambda: extract_fn(pdoc))
	for spec in by_phase["preprocess"]:
		_run_stage(spec, pdoc, ctx)
	for spec in by_phase["chunk"]:
		_run_stage(spec, pdoc, ctx)
	if not pdoc.chunks:
		_builtin(pdoc, "builtin:chunk", "chunk", lambda: chunk_fn(pdoc))
	for spec in by_phase["enrich"]:
		_run_stage(spec, pdoc, ctx)
	return pdoc


__all__ = [
	"PipelineChunk",
	"compute_pipeline_hash",
	"is_stale",
	"resolve_stages",
	"run_pipeline",
	"source_pipeline_hash",
]
