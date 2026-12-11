"""Whitelisted HTTP API for the Decision Runtime (PLAN.md §4.8, PR 2A).

Every function here is ``@frappe.whitelist()`` and capability-checked with
``huf.permissions.has_capability`` -- no DocType-permission-only endpoint. This is the
surface ``frontend/src/api/decisionApi.ts`` (not yet written) and the public API (PLAN.md
§3.12) both call; nothing else in HUF should construct a ``Decision Call`` query or call
``huf.ai.decision.service.run_policy`` directly on a caller's behalf.

Capabilities (PLAN.md §3.17):
    decision.run    -- run published policies (Playground/API), list/see own-origin calls.
    decision.author -- author/validate ad-hoc policy definitions, publish policy versions
                       is *not* included (that is decision.admin, PLAN.md §5.2 placement
                       table: "publish/retire policies" -> decision.admin).
    decision.admin  -- everything decision.author can plus pin a deployment, see all
                       Decision Calls regardless of origin, see raw/state fields on a call,
                       publish policy versions, see disabled/all Decision Models and their
                       deployments.

External API hardening: ``run_decision`` honours the ``decision_runtime_enabled`` kill
switch for external callers, requires the per-``Decision Policy`` ``allow_api_access``
opt-in, refuses ad-hoc definitions, and is rate limited (PLAN.md §3.12).
"""

from huf.ai.decision.api.common import _is_admin, _json_arg, require_capability  # noqa: F401
from huf.ai.decision.api.defaults import set_default_deployment  # noqa: F401
from huf.ai.decision.api.policy import (  # noqa: F401
	diff_policy_versions,
	list_policy_versions,
	publish_policy_version,
	set_active_version,
	set_api_access,
	validate_policy_definition,
)
from huf.ai.decision.api.read import (  # noqa: F401
	get_decision_capabilities,
	get_decision_call,
	list_decision_calls,
	list_decision_models,
	list_policy_summaries,
	save_decision_deployment,
	save_decision_model,
)
from huf.ai.decision.api.run import (  # noqa: F401
	_serialize_answer,
	_serialize_identity,
	_serialize_response,
	_serialize_service_result,
	_serialize_usage,
	run_decision,
)
from huf.ai.decision.api.stats import get_binding_stats  # noqa: F401
from huf.ai.decision.api.setup import get_setup_catalog, setup_deployment, test_deployment  # noqa: F401
from huf.ai.decision.api.evaluation import (  # noqa: F401
	get_followed_advice,
	get_policy_metrics,
	get_shadow_agreement,
	replay_policy,
)
