"""Decision Runtime route table (contract 2.8), appended to `registry.ROUTES`."""


def build_decision_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"POST", "/decisions/run", "runDecision",
			"Run a decision policy (Idempotency-Key header supported; ad-hoc questions and deployment pins need decisions:admin)",
			_ep_no_params("decisions", "handle_run_decision"),
			scope="decisions:run", tags=("decisions",),
			request_schema="DecisionRunRequest", response_schema="DecisionRunResponse",
		),
			Route(
			"GET", "/decisions/calls", "listDecisionCalls", "List decision calls",
			_ep_no_params("decisions", "handle_list_calls"),
			scope="decisions:read", tags=("decisions",),
			query_params=("limit", "cursor", "policy", "policy_version", "status", "surface", "mode"),
			response_schema="DecisionCallList",
		),
			Route(
			"GET", "/decisions/calls/{call_id}", "getDecisionCall", "Get one decision call (raw payload needs decisions:admin)",
			_ep("decisions", "handle_get_call", "call_id"),
			scope="decisions:read", tags=("decisions",), response_schema="DecisionCall",
		),
			Route(
			"GET", "/decisions/policies", "listDecisionPolicies", "List decision policies exposed to the API",
			_ep_no_params("decisions", "handle_list_policies"),
			scope="decisions:read", tags=("decisions",), query_params=("limit", "cursor"),
			response_schema="DecisionPolicyList",
		),
			Route(
			"GET", "/decisions/policies/{policy_name}", "getDecisionPolicy", "Get one decision policy",
			_ep("decisions", "handle_get_policy", "policy_name"),
			scope="decisions:read", tags=("decisions",), response_schema="DecisionPolicy",
		),
			Route(
			"GET", "/decisions/policies/{policy_name}/versions", "listDecisionPolicyVersions",
			"List versions of a decision policy",
			_ep("decisions", "handle_list_policy_versions", "policy_name"),
			scope="decisions:read", tags=("decisions",),
			response_schema="DecisionPolicyVersionList",
		),
			Route(
			"GET", "/decisions/models", "listDecisionModels", "List decision models (deployments need decisions:admin)",
			_ep_no_params("decisions", "handle_list_models"),
			scope="decisions:read", tags=("decisions",),
			response_schema="DecisionModelList",
		),
			Route(
			"GET", "/decisions/stats", "getDecisionStats", "Reliability and usage metrics for a policy",
			_ep_no_params("decisions", "handle_stats"),
			scope="decisions:read", tags=("decisions",),
			query_params=("policy", "policy_version", "surface", "from_date", "to_date"),
			response_schema="DecisionStats",
		),
			Route(
			"POST", "/decisions/evals/{eval_set}/runs", "startDecisionEvalRun", "Start an evaluation run",
			_ep("decisions", "handle_start_eval_run", "eval_set"),
			scope="decisions:evaluate", tags=("decisions",),
			request_schema="DecisionEvalRunRequest", response_schema="DecisionEvalRun",
		),
			Route(
			"GET", "/decisions/evals/runs/{run_id}", "getDecisionEvalRun", "Get an evaluation run",
			_ep("decisions", "handle_get_eval_run", "run_id"),
			scope="decisions:evaluate", tags=("decisions",), response_schema="DecisionEvalRun",
		),
			Route(
			"POST", "/compat/openai/decisions", "compatOpenAiDecisions",
			"OpenAI Decisions compatible ad-hoc call (disabled unless enabled in Agent Settings)",
			_ep_no_params("decisions_compat", "handle_openai_decisions"),
			scope="decisions:run", tags=("decisions", "compat"),
			request_schema="OpenAiDecisionsRequest", response_schema="OpenAiDecisionsResponse",
		),
			Route(
			"POST", "/compat/systemone", "compatSystemOne",
			"System One compatible ad-hoc call (disabled unless enabled in Agent Settings)",
			_ep_no_params("decisions_compat", "handle_systemone"),
			scope="decisions:run", tags=("decisions", "compat"),
			request_schema="SystemOneRequest", response_schema="SystemOneResponse",
		),
	)
