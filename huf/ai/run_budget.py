"""Run budget primitives for deadline, depth, and spend cap enforcement."""

from datetime import datetime, timedelta
import json

import frappe
from frappe.utils import get_datetime, cint, flt
from huf.ai.cost_calculator import get_model_pricing, _calculate_from_custom_pricing


class RunBudgetExceeded(frappe.ValidationError):
    """Raised when a run or its chain exceeds the configured deadline,
    recursion depth, or spend cap."""
    pass


AI_DISABLED = "ai_disabled"
FEATURE_MAP_HOOK = "huf_ai_feature_map"


class AIDisabled(RunBudgetExceeded):
    """Raised when the AI kill switch is off for the site or for the agent's feature.
    The message is the reason code ``ai_disabled``."""
    pass


def _site_switch_off() -> bool:
    """Site config ``huf_ai_disabled``; with no site bound there is no config, so nothing is off.

    A web process caches the site config when it starts, so ``bench set-config`` (the way an operator pulls
    the switch) would not stop it until a restart. The file is therefore read afresh as well; either source
    saying "off" switches AI off, and an unreadable file leaves the cached value in charge.
    """
    conf = getattr(frappe.local, "conf", None)
    if conf and cint(conf.get("huf_ai_disabled")):
        return True
    if not getattr(frappe.local, "site", None):
        return False
    try:
        return bool(cint(frappe.get_site_config().get("huf_ai_disabled")))
    except Exception:  # noqa: BLE001 - the switch must not break a run because the file is unreadable
        return False


def ai_policy(agent: str | None = None) -> dict:
    """The kill switch and spend cap that apply to ``agent``: ``{"enabled": bool, "spend_cap_usd": float}``.

    Site switch: site config ``huf_ai_disabled``. Apps declare providers in ``hooks.py``::

        huf_ai_feature_map = ["my_app.ai.feature_policy"]

    A provider is called with ``agent=<Agent name or None>`` and returns None when the agent is not
    one of its features, else a dict with optional ``enabled`` (False switches the feature off) and
    ``spend_cap_usd`` (its programme's cap; 0 or missing = none). Any provider can switch off; the
    lowest cap wins. A provider that fails counts as off (a kill switch must not fail open).
    """
    if _site_switch_off():
        return {"enabled": False, "spend_cap_usd": 0.0}
    enabled, caps = True, []
    for path in frappe.get_hooks(FEATURE_MAP_HOOK) or []:
        try:
            policy = frappe.get_attr(path)(agent=agent)
            if not policy:
                continue
            if not policy.get("enabled", True):
                enabled = False
            caps.append(flt(policy.get("spend_cap_usd")))
        except Exception:  # noqa: BLE001
            frappe.logger("huf").error(f"{FEATURE_MAP_HOOK}: provider {path} failed", exc_info=True)
            enabled = False
    return {"enabled": enabled, "spend_cap_usd": min((c for c in caps if c > 0), default=0.0)}


def assert_ai_enabled(agent: str | None = None) -> dict:
    """Return the policy for ``agent``, or raise :class:`AIDisabled` when AI is switched off."""
    policy = ai_policy(agent)
    if not policy["enabled"]:
        frappe.throw(AI_DISABLED, AIDisabled)
    return policy


def _lowest_cap(*caps: float) -> float:
    """The tightest of the caps that are set; 0 (unlimited) when none is."""
    return min((c for c in caps if c > 0), default=0)


class RunBudget:
    """Shared budget for a run and all child runs."""

    def __init__(self, deadline_at: datetime, max_turns_ceiling: int,
                 depth: int, ancestry: list, spend_cap_usd: float):
        self.deadline_at = deadline_at  # wall-clock deadline
        self.max_turns_ceiling = max_turns_ceiling  # int, server-enforced
        self.current_depth = depth  # current recursion depth
        self.ancestry = ancestry  # list of parent run IDs
        self.spend_cap_usd = spend_cap_usd  # cumulative cap for the chain
        self.spend_so_far_usd = 0.0  # updated as runs complete
        self.ai_disabled = False  # kill switch state of a rebuilt (queued) run

    def is_deadline_exceeded(self) -> bool:
        """Check if wall-clock deadline has passed."""
        if self.deadline_at is None:  # legacy run rows carry no deadline
            return False
        return datetime.now() > self.deadline_at

    def check_deadline(self):
        """Raise if AI was switched off for this run, or if the deadline is exceeded.

        The site switch is read live, so it also stops runs that started before it was turned off.
        """
        if self.ai_disabled or _site_switch_off():
            frappe.throw(AI_DISABLED, AIDisabled)
        if self.is_deadline_exceeded():
            frappe.throw("Run budget deadline exceeded",
                       RunBudgetExceeded)

    def check_depth(self, max_depth: int = None):
        """Raise if recursion depth ceiling exceeded."""
        if max_depth is None:
            max_depth = cint(frappe.db.get_single_value("Agent Settings", "max_depth")) or 5
        if self.current_depth >= max_depth:
            frappe.throw(f"Recursion depth {self.current_depth} exceeds ceiling {max_depth}",
                       RunBudgetExceeded)

    def check_spend(self, estimated_cost_usd: float):
        """Raise if adding estimated cost would exceed cap. A cap of 0 means unlimited."""
        if not self.spend_cap_usd:
            return
        if self.spend_so_far_usd + estimated_cost_usd > self.spend_cap_usd:
            frappe.throw(f"Spend {estimated_cost_usd} exceeds remaining budget",
                       RunBudgetExceeded)

    @staticmethod
    def from_agent(agent_doc, parent_run_id: str = None,
                   deadline_secs: int = None) -> "RunBudget":
        """Create a RunBudget for a new run.

        ``parent_run_id`` names a row in the ``Agent Run`` doctype (the field
        on Agent Run itself is ``parent_run``, not ``parent_run_id`` —
        `huf/ai/agent/integration.py:1257`). Ancestry/depth are read from the
        ``budget_depth``/``budget_ancestry`` fields that ST-09.8 adds to
        Agent Run, not from fields named ``depth``/``ancestry`` (Agent Run
        has neither today).
        """
        policy = assert_ai_enabled(getattr(agent_doc, "name", None))
        if deadline_secs is None:
            deadline_secs = cint(frappe.db.get_single_value("Agent Settings",
                                            "deadline_seconds")) or 900
        max_turns = effective_max_turns(agent_doc.max_turns)
        # spend_cap_usd == 0 means unlimited (see ST-09.4); do not coalesce
        # a falsy site-wide value into a non-zero default — that inverts
        # "unlimited" into a hard cap (reviewer item 12).
        spend_cap = frappe.db.get_single_value("Agent Settings", "spend_cap_usd")
        spend_cap = flt(spend_cap) if spend_cap is not None else 0
        spend_cap = _lowest_cap(spend_cap, policy["spend_cap_usd"])

        ancestry = []
        current_depth = 0
        if parent_run_id:
            parent_run = frappe.get_value("Agent Run", parent_run_id,
                                         ["budget_ancestry", "budget_depth"], as_dict=True)
            parent_ancestry = frappe.parse_json(parent_run.get("budget_ancestry")) if parent_run.get("budget_ancestry") else []
            ancestry = parent_ancestry + [parent_run_id]
            current_depth = (parent_run.get("budget_depth") or 0) + 1

        return RunBudget(
            deadline_at=datetime.now() + timedelta(seconds=deadline_secs),
            max_turns_ceiling=max_turns,
            depth=current_depth,
            ancestry=ancestry,
            spend_cap_usd=spend_cap
        )

    @staticmethod
    def from_run_doc(run_doc) -> "RunBudget":
        """Rebuild a RunBudget from persisted fields on an Agent Run document.

        This reads the four budget fields added by ST-09.8:
        - budget_deadline_at (DateTime): the deadline when the run started
        - budget_depth (Int): the depth of this run in the chain
        - budget_ancestry (JSON): list of parent run IDs
        - budget_spend_usd (Float): actual spend for this run
        """
        deadline_at = run_doc.get("budget_deadline_at")
        if isinstance(deadline_at, str):
            deadline_at = get_datetime(deadline_at)
        if not deadline_at:
            # Rows created before the budget fields existed (e.g. after an upgrade) have NULL here.
            deadline_at = datetime.now() + timedelta(seconds=900)

        ancestry = run_doc.get("budget_ancestry")
        if isinstance(ancestry, str):
            ancestry = frappe.parse_json(ancestry)
        if not ancestry:
            ancestry = []

        # Fetch settings for spend cap
        spend_cap = frappe.db.get_single_value("Agent Settings", "spend_cap_usd")
        spend_cap = flt(spend_cap) if spend_cap is not None else 0
        policy = ai_policy(run_doc.get("agent"))
        spend_cap = _lowest_cap(spend_cap, policy["spend_cap_usd"])

        budget = RunBudget(
            deadline_at=deadline_at,
            max_turns_ceiling=max_turns_ceiling(),
            depth=run_doc.get("budget_depth") or 0,
            ancestry=ancestry,
            spend_cap_usd=spend_cap
        )
        budget.spend_so_far_usd = run_doc.get("budget_spend_usd") or 0.0
        # Not raised here: the queued worker rebuilds the budget before it owns the run. The
        # check_deadline() ahead of every provider call raises, so the run is failed normally.
        budget.ai_disabled = not policy["enabled"]
        return budget


def get_current_budget() -> RunBudget:
    """Get the current run's budget from the context var, or return a default.

    This is an in-process cache only and does not cross process boundaries.
    Callers that cross a process boundary must rebuild the budget from the
    persisted fields on the Agent Run document using RunBudget.from_run_doc().
    """
    # Import here to avoid circular import at module load time
    import contextvars

    # Define the context var at module level
    if not hasattr(get_current_budget, '_context_var'):
        get_current_budget._context_var = contextvars.ContextVar('huf_current_budget', default=None)

    budget = get_current_budget._context_var.get()
    if budget is None:
        # Return a default budget (depth 0, unlimited deadline/spend)
        budget = RunBudget(
            deadline_at=datetime.now() + timedelta(seconds=900),
            max_turns_ceiling=DEFAULT_MAX_TURNS,
            depth=0,
            ancestry=[],
            spend_cap_usd=0
        )
    return budget


def peek_current_budget() -> RunBudget | None:
    """The budget set in this context, or None (no default), so a caller can restore it."""
    var = getattr(get_current_budget, '_context_var', None)
    return var.get() if var else None


def set_current_budget(budget: RunBudget):
    """Set the current run's budget in the context var.

    This is for in-process caching only within a single call stack.
    """
    import contextvars

    if not hasattr(get_current_budget, '_context_var'):
        get_current_budget._context_var = contextvars.ContextVar('huf_current_budget', default=None)

    get_current_budget._context_var.set(budget)


def _estimate_from_litellm_price_map(model: str, provider: str | None = None) -> float:
    """Estimate a default run (1000 input, 500 output tokens) from litellm.model_cost.

    Returns 0.0 when litellm is unavailable or does not know the model.
    """
    try:
        import litellm

        price_map = litellm.model_cost
        entry = None
        # Imported lazily: providers.litellm imports run_budget at module top.
        from huf.ai.providers.litellm import _normalize_model_name

        normalized = _normalize_model_name(model, provider) if provider else None
        for key in (model, normalized, model.split("/", 1)[-1]):
            if key and isinstance(price_map.get(key), dict):
                entry = price_map[key]
                break
        if not entry:
            return 0.0
        input_price = entry.get("input_cost_per_token") or 0.0
        output_price = entry.get("output_cost_per_token") or 0.0
        return max(0.0, 1000 * input_price + 500 * output_price)
    except Exception:  # noqa: BLE001
        return 0.0


def estimate_run_cost(agent_doc, model: str = None, provider: str = None) -> float:
    """Estimate the cost of running an agent.

    Sums: input_tokens * input_price + output_tokens * output_price.
    Uses cached token counts from the agent's prompt and prior runs in the
    chain if available; falls back to a reasonable default estimate.

    Args:
        agent_doc: The Agent document
        model: Model name (defaults to agent_doc.model)
        provider: Provider name (defaults to agent_doc.provider)

    Returns:
        Estimated cost in USD
    """
    if model is None:
        model = agent_doc.model
    if provider is None:
        provider = agent_doc.provider

    if not model:
        # No model configured, cannot estimate
        return 0.0

    try:
        # Get pricing information for the model
        pricing = get_model_pricing(model)
        if not pricing:
            # No pricing available, fall back to conservative default estimate
            # Assume ~1000 input tokens and ~500 output tokens for a typical run
            # and use LiteLLM's built-in price map if it knows the model.
            return _estimate_from_litellm_price_map(model, provider)

        # Calculate using known pricing
        # Default estimate: 1000 input tokens, 500 output tokens
        input_tokens = 1000
        output_tokens = 500

        # Try to get more accurate estimates from prior runs if available
        # Look for recent Agent Run records with this agent and model
        try:
            prior_runs = frappe.db.get_list(
                "Agent Run",
                filters={
                    "agent": agent_doc.name,
                    "model": model,
                },
                fields=["input_tokens", "output_tokens"],
                order_by="creation desc",
                limit_page_length=5,
            )
            if prior_runs:
                # Average the last 5 runs
                avg_input = sum(r.get("input_tokens") or 0 for r in prior_runs) / len(prior_runs)
                avg_output = sum(r.get("output_tokens") or 0 for r in prior_runs) / len(prior_runs)
                if avg_input > 0:
                    input_tokens = int(avg_input)
                if avg_output > 0:
                    output_tokens = int(avg_output)
        except Exception:
            # If we can't get prior runs, just use defaults
            pass

        # Use the custom pricing to calculate cost
        estimated_cost = _calculate_from_custom_pricing(
            pricing,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        return max(0.0, estimated_cost)
    except Exception as e:
        frappe.logger("huf").warning(f"Failed to estimate run cost for {model}: {str(e)}")
        return 0.0


MAX_ROUNDS_MESSAGE = "Agent stopped after max rounds of tool calls."
MAX_TURNS_ERROR = (
    "The agent reached its maximum number of tool-call turns before finishing. "
    "Increase the agent's max turns (capped by Agent Settings) or simplify the request."
)


DEFAULT_MAX_TURNS = 20  # agent.max_turns unset/0, and the ceiling when Agent Settings has none


def max_turns_ceiling() -> int:
    """Site-wide Agent Settings.max_turns_ceiling (DEFAULT_MAX_TURNS when unset)."""
    return cint(frappe.db.get_single_value("Agent Settings", "max_turns_ceiling")) or DEFAULT_MAX_TURNS


def effective_max_turns(agent_max_turns, default: int = DEFAULT_MAX_TURNS) -> int:
    """min(agent.max_turns, Agent Settings.max_turns_ceiling); the one place the default lives."""
    return max(1, min(cint(agent_max_turns) or default, max_turns_ceiling()))


def tool_result_pending_approval(result) -> bool:
    """True when a tool result says the call is parked awaiting a human decision.

    Covers the legacy ``approval_required`` shape and the confirmation-gate payload
    (``type: confirmation_request`` / ``requires_confirmation`` with a pending state).
    """
    if isinstance(result, str):
        text = result.strip()
        if not text.startswith("{"):
            return False
        try:
            import json

            result = json.loads(text)
        except ValueError:
            return False
    if not isinstance(result, dict):
        return False
    if result.get("approval_required") or result.get("status") == "approval_required":
        return True
    if result.get("type") == "confirmation_request" or result.get("requires_confirmation"):
        return str(result.get("state") or "pending").lower() == "pending"
    return False


def tool_result_error(result):
    """Return an error message when a tool_result dict signals failure, else None."""
    if isinstance(result, str) and result.lstrip().startswith("{"):
        # The procedure/flow binding wrappers hand the model a JSON string.
        try:
            parsed = json.loads(result)
        except ValueError:
            parsed = None
        result = parsed if isinstance(parsed, dict) else result
    if not isinstance(result, dict):
        return None
    msg = result.get("error") or result.get("message")
    if tool_result_pending_approval(result):
        return None
    if result.get("isError") or result.get("success") is False:
        return str(msg or "Tool reported failure.")
    # Bound-procedure wrapper envelope: {"ok": false, "status": ..., "error": ...}
    # not_applicable is a designed decline/fallback to the model, not an error.
    if result.get("ok") is False and str(result.get("status") or "").lower() in ("failed", "error"):
        return str(msg or f"Procedure ended with status {result.get('status')}.")
    return None
