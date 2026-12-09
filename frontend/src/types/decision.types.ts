/**
 * Shared Decision Runtime types. Owned by lane L2; other lanes request
 * additions. `decisionApi.ts` re-exports these.
 */

/**
 * Decision Model option for pickers and dropdowns
 */
export interface DecisionModel {
  name: string;
  model_key: string;
  model_name: string;
  family: string;
  canonical_version: string;
  display_name: string;
  enabled: number;
  context_limit: number;
  state_limit: number;
  deployments?: DecisionDeployment[];
  /** Admin callers: enabled with at least one working deployment. Usable models are listed first. */
  usable?: boolean;
  /** Admin callers: name of the one deployment that is this model's default, or null. */
  default_deployment?: string | null;
}

/**
 * Decision Deployment (admin only)
 */
export interface DecisionDeployment {
  name: string;
  deployment_name: string;
  provider: string;
  provider_model_id: string;
  wire_protocol: string;
  enabled: number;
  is_default_for_model: number;
  priority: number;
  health_status: string;
  last_healthcheck: string;
  latency_budget_ms: number;
}

/**
 * Answer to a single question in a decision response
 */
export interface DecisionAnswer {
  question_id: string;
  kind: string;
  value: unknown;
  probabilities: Record<string, number> | null;
  confidence: number;
  backend_metadata?: Record<string, unknown>;
}

/**
 * Identity of the model/deployment that handled the decision
 */
export interface DecisionIdentity {
  model_class: string;
  model_family: string;
  canonical_model: string;
  canonical_version: string;
  provider: string;
  deployment: string;
  provider_model_id: string;
}

/**
 * Usage statistics for a decision run
 */
export interface DecisionUsage {
  input_tokens: number;
  output_tokens: number;
  cost: number;
  cost_source: string;
}

/**
 * Response from a decision run (in run_decision result)
 */
export interface DecisionResponse {
  status: string;
  answers: Record<string, DecisionAnswer>;
  identity: DecisionIdentity;
  requested_identity: DecisionIdentity;
  backend_adapter: string;
  requested_model: string;
  requested_model_version: string;
  resolved_model: string;
  resolved_model_version: string;
  usage: DecisionUsage;
  latency_ms: number;
  error_code: string | null;
  policy_fallback_action: string | null;
  gate_result: string | null;
  deployment_selection_source: string;
  deployment_fallback_count: number;
  deployment_fallback_chain: string[];
}

/**
 * Result from run_decision
 */
export interface RunDecisionResult {
  status: string;
  decision_call: string;
  fallback_action: string | null;
  response: DecisionResponse | null;
}

/**
 * Candidate/option for select/score questions
 */
export interface DecisionCandidate {
  id: string;
  description: string;
}

/**
 * Catalog entry for setup wizard
 */
export interface SetupCatalogEntry {
  provider_brand: string;
  model_name: string;
  canonical_model: string;
  model_family: string;
  model_class: string;
  wire_protocol: string;
  endpoint_path: string;
  base_url: string;
  provider_ready: boolean;
  key?: string;
  verification?: string;
  litellm_model?: string;
  notes?: string;
  enabled?: boolean;
  providers?: string[];
}

/** Caller's decision capabilities plus the runtime kill-switch state. */
export interface DecisionCapabilitiesInfo {
  user: string;
  capabilities: Record<'decision.run' | 'decision.author' | 'decision.admin', boolean>;
  can_run: boolean;
  can_author: boolean;
  can_admin: boolean;
  runtime_enabled: boolean;
}

/**
 * Transport available for Decision Deployments (contract 2.1).
 */
export interface TransportInfo {
  id: string;
  label: string;
  default_endpoint_path: string;
  available: boolean;
  unavailable_reason: string | null;
  config_fields: Array<{
    fieldname: string;
    label: string;
    fieldtype: string;
    required?: boolean;
    secret?: boolean;
  }>;
}

/**
 * Decision trace attached to decide tool results and the `decision.trace`
 * run event (contract 2.5). Mirrors the backend object exactly.
 */
export interface DecisionTrace {
  decision_call: string | null;
  policy: string;
  policy_version: number | null;
  surface:
    | 'agent_tool'
    | 'tool_selection'
    | 'rag_filter'
    | 'model_routing'
    | 'guardrail_input'
    | 'guardrail_output'
    | 'context_relevance'
    | 'output_verification'
    | 'agent_routing'
    | 'skill_selection'
    | 'procedure_selection';
  mode: 'shadow' | 'advise' | 'enforce';
  outcome: 'answered' | 'abstained' | 'error' | 'blocked';
  answers: Array<{ question: string; value: unknown; confidence: number }>;
  deployment: string;
  latency_ms: number;
  cost: number;
  error_code: string | null;
}

/**
 * Capabilities gating Decision Runtime pages and actions.
 */
export type DecisionCapability = 'decision.run' | 'decision.author' | 'decision.admin';
