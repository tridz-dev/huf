"""Evaluation service: policy metrics, shadow agreement, followed-advice, replay (PLAN.md §3.13, IP §19).

T10.01 (PR 10). Backs four whitelisted ``huf.ai.decision.api`` endpoints
(``get_policy_metrics``, ``get_shadow_agreement``, ``get_followed_advice``, ``replay_policy``).
Every read here goes through ``frappe.get_list``/``frappe.get_doc``, so D5 row-level visibility
(``huf.huf.doctype.decision_call.decision_call.get_permission_query_conditions`` /
``has_permission``) applies exactly as it does to ``api.list_decision_calls`` -- this module
does not re-implement or bypass it. Capability gating (``decision.run``) is the API layer's job
(``api._require``), not this module's -- these functions are plain, capability-agnostic, and
therefore directly unit-testable.

IMPORTANT -- what "agreement" and "followed-advice" can and cannot measure today
==================================================================================

PLAN.md §3.13 describes "Shadow agreement ... per binding, Shadow answer vs what actually
happened (tool loaded, model used, branch taken)" and, for Advise, "how often the LLM chose the
top suggested candidate." Two things make an exact version of that unavailable today, and both
are read-only facts about the surrounding code, not something this task's file scope (this
module, ``api.py``, its own tests) can fix:

1. **``Decision Call.shadow_of`` is never populated.** It exists on the DocType ("Reference to
   the production outcome this shadow call was comparing against") and ``DecisionOrigin`` carries
   a ``shadow_of`` field end to end (``service.py`` -> ``persistence.py``), but no caller
   anywhere in the tree -- ``agent_surfaces.py``, ``model_routing.py``,
   ``huf/ai/tools/lazy_discovery.py`` -- ever constructs a ``DecisionOrigin`` with it set. This
   also follows from how bindings work: one ``Agent Decision Binding`` row has exactly one mode
   (Off/Shadow/Advise/Enforce), so a Shadow-mode binding never *also* produces a same-turn
   Enforce decision on the same surface to link against -- there is no "production outcome"
   *decision* to point ``shadow_of`` at, only the caller's own non-decision default behavior.
   Verified by grep (`rg -n 'shadow_of=' huf/ai huf/huf`, excluding pure pass-throughs): the only
   non-``None`` write path is ``service._capturing_sink`` copying ``origin.shadow_of`` straight
   through, and every origin constructed by a real surface leaves it unset.

2. **The two other fields the plan's parenthetical names ("tool loaded", "model used") are not
   on ``Decision Call`` either.** They live on separate doctypes that a Decision Call links to
   only via its own ``agent_run`` -- ``Agent Run.model`` (the model actually used for that run)
   and ``Agent Tool Call`` (one row per tool actually invoked, with its own ``agent_run`` link
   and ``tool`` field). "Branch taken" (Flow routing) has no equivalent recorded field found
   anywhere in this tree as of T10.01 -- Flow Run does not persist which branch a Flow Decision
   Router node actually took as a queryable field, so Flow-surface agreement is not computed.

Given that, this module computes agreement/followed-advice **by correlation through
``agent_run``**, only for the two surfaces where a same-run "actual outcome" is queryable, and
returns an explicit ``measurable`` / ``not_measurable`` split rather than one blended number for
every surface (this mirrors the IP §19.3 instruction: "Do not ship one generic 'Decision
accuracy' number for heterogeneous surfaces."):

- **Model Routing** (Shadow only -- it is not in ``binding.ADVISE_SURFACES``): the Shadow
  Decision Call's top-scored candidate id is a ``Decision`` ``AI Model`` docname (see
  ``model_routing.route_agent_model``: ``Option(item.model, ...)`` where ``item.model`` is the
  same docname ``Agent Run.model`` stores for the run that actually executed). Matched when they
  are equal.
- **Tool Selection** (Shadow and Advise): the Shadow/Advise Decision Call's top-scored candidate
  id is compared against the set of ``Agent Tool Call.tool`` values for the same ``agent_run``.
  **Caveat, documented rather than hidden**: ``huf/ai/tools/lazy_discovery.py`` runs Tool
  Selection at two different granularities under the same surface name -- group-level
  (``handle_list_tool_groups``, candidate id = a tool group/service name) and tool-level
  (``handle_search_tools``, candidate id = an individual ``tool_name``, the same value
  ``Agent Tool Call.tool`` records). A ``Decision Call`` row does not record which of the two
  produced it, so this module can only equality-match against ``Agent Tool Call.tool``, which is
  correct for tool-level calls and will under-count (report "no match") for group-level calls
  whose candidate id is a group name, not a tool name. This is a known, accepted imprecision;
  the alternative (attempting to resolve a group id to its member tools and match "is the actual
  tool a member of this group") is not implemented here to keep the correlation you can actually
  audit through one field.

Every other Advise-eligible surface (``Skill Selection``, ``Procedure Selection``,
``Agent Routing``, ``RAG Filter``) and every Shadow-eligible surface outside the two above
(``Context Relevance``, ``Input Guardrail``, ``Output Guardrail``, ``Output Verification``, the
``decide`` tool's ``Agent Tool`` surface) have **no** actual-outcome doctype/field this module
found to correlate against, so calls on those surfaces are always reported under
``not_measurable`` with a ``reason`` string, never silently dropped or guessed at. A later task
(T2B.11/T2B.10 or the UI built on top of this in T10.03) should treat ``measurable_surfaces``
below as the authoritative, current list -- not assume every surface row has a number.

Replay's own limitations (``replay_policy`` docstring below) are documented at the point of use.
"""

from huf.ai.decision.evaluation.agreement import (  # noqa: F401
	_actual_model_for_agent_run,
	_actual_tools_for_agent_run,
	get_followed_advice,
	get_shadow_agreement,
)
from huf.ai.decision.evaluation.common import MEASURABLE_SURFACES  # noqa: F401
from huf.ai.decision.evaluation.metrics import get_policy_metrics  # noqa: F401
from huf.ai.decision.evaluation.replay import replay_policy  # noqa: F401


from huf.ai.decision.evaluation.runner import (  # noqa: F401,E402
	cancel_eval_run,
	get_eval_run,
	start_eval_run,
)
from huf.ai.decision.evaluation.compare import compare_eval_runs  # noqa: F401,E402
