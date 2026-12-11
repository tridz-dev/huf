"""Portable Agent Decision Binding resolution."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# Surfaces that support Advise mode. Must match Agent Decision Binding surface options exactly.
ADVISE_SURFACES = {
	"Tool Selection",
	"Skill Selection",
	"Procedure Selection",
	"Agent Routing",
	"RAG Filter",
}


@dataclass(frozen=True, slots=True)
class ResolvedBinding:
	surface: str
	policy: str
	mode: str
	priority: int


def resolve_agent_decision_binding(agent_doc: Any, surface: str, *, requested_mode: str | None = None) -> ResolvedBinding | None:
	"""Resolve one enabled binding without coupling it to a provider.

	Bindings default to Off; callers must explicitly request Shadow or Enforce. The
	resolver returns the highest-priority matching binding and never infers one from
	the Agent's normal model/provider configuration.
	"""
	bindings: Iterable[Any] = getattr(agent_doc, "decision_bindings", None) or ()
	matches = []
	for binding in bindings:
		if not getattr(binding, "enabled", True) or getattr(binding, "surface", None) != surface:
			continue
		mode = getattr(binding, "mode", "Off") or "Off"
		if mode == "Advise" and surface not in ADVISE_SURFACES:
			mode = "Off"
		if mode == "Off" or (requested_mode is not None and mode != requested_mode):
			continue
		policy = getattr(binding, "policy", None)
		if not isinstance(policy, str) or not policy.strip():
			continue
		matches.append(ResolvedBinding(surface=surface, policy=policy, mode=mode, priority=max(0, int(getattr(binding, "priority", 100) or 0))))
	return min(matches, key=lambda item: (item.priority, item.policy)) if matches else None


#: Declared candidate provenance per surface (names of ``CandidateSource`` members).
_SURFACE_CANDIDATE_SOURCE_NAMES = {
	"Tool Selection": "PERMISSION_FILTERED_TOOLS",
	"Skill Selection": "PERMITTED_SKILLS",
	"Procedure Selection": "BOUND_ALLOWED_PROCEDURES",
	"Agent Routing": "AUTHORIZED_AGENTS",
	"Model Routing": "ROUTEABLE_MODELS",
	"RAG Filter": "AUTHORIZED_KNOWLEDGE_CHUNKS",
	"Context Relevance": "COMPLETED_TOOL_EXCHANGES",
}


class _SourceMap(dict):
	def get(self, surface, default=None):  # lazy so binding.py stays import-light
		from huf.ai.decision.types import CandidateSource

		name = _SURFACE_CANDIDATE_SOURCE_NAMES.get(surface)
		return CandidateSource[name] if name else default


_SURFACE_CANDIDATE_SOURCE = _SourceMap()


@dataclass(frozen=True, slots=True)
class BindingSpec:
	"""One effective binding for a surface: what ``resolve_bindings`` returns per surface."""

	surface: str
	policy: str
	mode: str
	threshold: float | None = None
	fallback: str = "default"


@dataclass(frozen=True, slots=True)
class SurfaceResult:
	"""Outcome of :func:`run_surface`. ``trace`` follows contract section 2.5."""

	surface: str
	decision: Any  # agent_surfaces.SurfaceDecision | None (None means: keep the default)
	trace: dict | None


def resolve_bindings(agent: str) -> dict[str, BindingSpec]:
	"""Effective binding per surface for ``agent`` (surface -> spec), Off/disabled rows dropped."""
	import frappe

	agent_doc = frappe.get_cached_doc("Agent", agent)
	specs: dict[str, BindingSpec] = {}
	for row in getattr(agent_doc, "decision_bindings", None) or ():
		surface = getattr(row, "surface", None)
		if not surface or surface in specs:
			continue
		resolved = resolve_agent_decision_binding(agent_doc, surface)
		if resolved is not None:
			specs[surface] = BindingSpec(surface=surface, policy=resolved.policy, mode=resolved.mode)
	return specs


def run_surface(
	surface: str,
	*,
	agent: str,
	state: dict,
	candidates: list | None,
	agent_run: str | None,
	conversation: str | None,
) -> SurfaceResult:
	"""Run the agent's binding for ``surface`` and return the decision plus its trace.

	``candidates`` is the caller's own eligible set (I-DR1: a decision only narrows it); each
	item is an id string, an ``{id, description}`` dict or an ``Option``. Never raises: any
	failure, a missing binding or a disabled runtime yields ``SurfaceResult(decision=None)``.
	"""
	import frappe

	from huf.ai.decision.agent_surfaces import decide_for_surface
	from huf.ai.decision.types import DecisionOrigin, Option

	try:
		options = tuple(
			item
			if isinstance(item, Option)
			else Option(str(item.get("id")), str(item.get("description") or "")) if isinstance(item, dict) else Option(str(item), "")
			for item in (candidates or ())
		)
		origin = DecisionOrigin(
			origin_type="Agent Run",
			agent=agent,
			agent_run=agent_run,
			conversation=conversation,
			owner_user=getattr(frappe.session, "user", None),
		)
		decision = decide_for_surface(
			frappe.get_cached_doc("Agent", agent),
			surface,
			options,
			state,
			origin,
			candidate_source=_SURFACE_CANDIDATE_SOURCE.get(surface) if options else None,
			candidate_resolver_id=f"run_surface:{surface}" if options else None,
		)
	except Exception:  # noqa: BLE001 - surfaces never break the agent run
		return SurfaceResult(surface=surface, decision=None, trace=None)
	return SurfaceResult(surface=surface, decision=decision, trace=getattr(decision, "trace", None))
