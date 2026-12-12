import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

import type {
  DecisionModel,
  RunDecisionResult,
  DecisionCandidate,
  SetupCatalogEntry,
  DecisionCapabilitiesInfo,
} from '@/types/decision.types';

export type {
  DecisionModel,
  DecisionDeployment,
  DecisionAnswer,
  DecisionIdentity,
  DecisionUsage,
  DecisionResponse,
  RunDecisionResult,
  DecisionCandidate,
  SetupCatalogEntry,
  TransportInfo,
  DecisionTrace,
  DecisionCapability,
  DecisionCapabilitiesInfo,
} from '@/types/decision.types';

/**
 * Run a decision for the Playground or public API.
 *
 * Supports either a published policy or an ad-hoc definition.
 * Requires `decision.run` capability. Ad-hoc definitions also require `decision.author`.
 */
export async function runDecision(params: {
  policy?: string;
  definition?: Record<string, unknown> | string;
  decision_model?: string;
  state?: string | Record<string, unknown>;
  candidates?: DecisionCandidate[];
  candidate_source?: string;
  candidate_resolver_id?: string;
  policy_version?: string;
  pinned_deployment?: string;
  latency_budget_ms?: number;
  surface?: string;
  origin_type?: 'Playground' | 'API';
}): Promise<RunDecisionResult> {
  try {
    const result = await call.post('huf.ai.decision.api.run_decision', {
      policy: params.policy,
      definition: typeof params.definition === 'string' ? params.definition : JSON.stringify(params.definition),
      decision_model: params.decision_model,
      state: typeof params.state === 'string' ? params.state : JSON.stringify(params.state),
      candidates: params.candidates ? JSON.stringify(params.candidates) : undefined,
      // Without caller-supplied candidates, select questions draw on the policy's own options.
      candidate_source: params.candidate_source ?? (params.candidates?.length ? undefined : 'policy_options'),
      candidate_resolver_id: params.candidate_resolver_id,
      policy_version: params.policy_version,
      pinned_deployment: params.pinned_deployment,
      latency_budget_ms: params.latency_budget_ms,
      surface: params.surface,
      origin_type: params.origin_type || 'Playground',
    });
    return result.message as RunDecisionResult;
  } catch (error) {
    handleFrappeError(error, 'Error running decision');
    throw error;
  }
}

/**
 * List Decision Models for the Playground picker and Decision tab.
 *
 * Non-admin users see only enabled models without deployment details.
 * Admin users see all models (enabled and disabled) with full deployment chains.
 * Requires `decision.run` capability.
 */
export async function listDecisionModels(): Promise<DecisionModel[]> {
  try {
    const result = await call.get('huf.ai.decision.api.list_decision_models', {});
    return result.message as DecisionModel[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching decision models');
    return [];
  }
}

/**
 * Get a single Decision Call for detail view.
 *
 * Visibility is governed by D5 (owner of originating run or decision.admin).
 * Raw fields (answer_json, state_snapshot) are only included for admin users.
 * Requires `decision.run` capability.
 */
export async function getDecisionCall(name: string): Promise<Record<string, unknown>> {
  try {
    const result = await call.get('huf.ai.decision.api.get_decision_call', {
      name,
    });
    return result.message as Record<string, unknown>;
  } catch (error) {
    handleFrappeError(error, `Error fetching decision call ${name}`);
    throw error;
  }
}

/**
 * Pagination response for decision calls
 */
export interface DecisionCallListResponse {
  rows: Record<string, unknown>[];
  total: number;
  limit_start: number;
  limit_page_length: number;
}

/**
 * List Decision Calls for the Executions tab.
 *
 * Supports filtering by: surface, policy, policy_version, mode, status, origin_type,
 * decision_model, agent, agent_run, flow_run, automation, conversation, owner_user.
 * Row visibility is governed by D5.
 * Requires `decision.run` capability.
 */
export async function listDecisionCalls(params?: {
  filters?: Record<string, unknown>;
  limit_start?: number;
  limit_page_length?: number;
  order_by?: string;
}): Promise<DecisionCallListResponse> {
  try {
    const result = await call.get('huf.ai.decision.api.list_decision_calls', {
      filters: params?.filters ? JSON.stringify(params.filters) : undefined,
      limit_start: params?.limit_start,
      limit_page_length: params?.limit_page_length,
      order_by: params?.order_by,
    });
    return result.message as DecisionCallListResponse;
  } catch (error) {
    handleFrappeError(error, 'Error fetching decision calls');
    return { rows: [], total: 0, limit_start: 0, limit_page_length: 50 };
  }
}

/**
 * Validation result for a policy definition
 */
export interface ValidatePolicyResult {
  valid: boolean;
  error_code?: string;
  message?: string;
  policy_id?: string;
  fingerprint?: string;
  question_count?: number;
  question_ids?: string[];
  required_modalities?: string[];
}

/**
 * Validate an ad-hoc/draft policy definition.
 *
 * Does not save or run the policy. Returns validation errors without throwing.
 * Requires `decision.author` capability.
 */
export async function validatePolicyDefinition(definition: Record<string, unknown>): Promise<ValidatePolicyResult> {
  try {
    const result = await call.post('huf.ai.decision.api.validate_policy_definition', {
      definition: JSON.stringify(definition),
    });
    return result.message as ValidatePolicyResult;
  } catch (error) {
    handleFrappeError(error, 'Error validating policy definition');
    return { valid: false, error_code: 'error', message: 'Validation failed' };
  }
}

/**
 * Publish a Decision Policy version.
 *
 * Creates a new Decision Policy Version from the current definition_json.
 * Requires `decision.admin` capability.
 */
export async function publishPolicyVersion(
  policy: string
): Promise<{ policy: string; version: string }> {
  try {
    const result = await call.post('huf.ai.decision.api.publish_policy_version', {
      policy,
    });
    return result.message as { policy: string; version: string };
  } catch (error) {
    handleFrappeError(error, `Error publishing policy version for ${policy}`);
    throw error;
  }
}

/**
 * Get setup catalog for the setup wizard.
 *
 * Lists available deployment options from the catalog, filtered to providers
 * that have API keys configured (or use local backends).
 * Requires `decision.admin` capability.
 */
export async function getSetupCatalog(): Promise<SetupCatalogEntry[]> {
  try {
    const result = await call.get('huf.ai.decision.api.get_setup_catalog', { detailed: 1 });
    const message = result.message as SetupCatalogEntry[] | { entries?: SetupCatalogEntry[] };
    return Array.isArray(message) ? message : (message?.entries ?? []);
  } catch (error) {
    handleFrappeError(error, 'Error fetching setup catalog');
    return [];
  }
}

/**
 * Setup result
 */
export interface SetupDeploymentResult {
  deployment: string;
  ai_model: string;
  probe: {
    status: 'success' | 'failed' | 'skipped';
    latency_ms: number;
    error_code: string | null;
  };
}

/**
 * Set up a Decision Deployment idempotently.
 *
 * Creates or reuses AI Model and the Decision Model hierarchy, creates a Deployment,
 * and runs a test probe. If probe succeeds, deployment is enabled; if it fails, it
 * is saved disabled with the error.
 * Requires `decision.admin` capability.
 */
export async function setupDeployment(
  provider: string,
  model_name: string
): Promise<SetupDeploymentResult> {
  try {
    const result = await call.post('huf.ai.decision.api.setup_deployment', {
      provider,
      model_name,
    });
    return result.message as SetupDeploymentResult;
  } catch (error) {
    handleFrappeError(error, 'Error setting up deployment');
    throw error;
  }
}

/**
 * Test result for a deployment
 */
export interface TestDeploymentResult {
  status: 'success' | 'failed';
  latency_ms: number;
  error_code: string | null;
}

/**
 * Test a Decision Deployment connection.
 *
 * Sends a minimal judge probe through the backend and records the result in
 * the deployment's health status fields.
 * Requires `decision.admin` capability.
 */
export async function testDeployment(deployment: string): Promise<TestDeploymentResult> {
  try {
    const result = await call.post('huf.ai.decision.api.test_deployment', {
      deployment,
    });
    return result.message as TestDeploymentResult;
  } catch (error) {
    handleFrappeError(error, `Error testing deployment ${deployment}`);
    throw error;
  }
}

/**
 * Stats for a single binding (last 7 days)
 */
export interface BindingStats {
  binding_id: string;
  surface: string;
  policy: string;
  mode: string;
  enabled: number;
  stats: {
    calls: number;
    fallback_rate: number;
    p95_latency_ms: number;
    shadow_agreement: number | null;
    advise_followed_rate: number | null;
  };
}

/**
 * Response from get_binding_stats
 */
export interface GetBindingStatsResult {
  agent: string;
  bindings: BindingStats[];
}

/**
 * Get binding statistics for an agent (last 7 days).
 *
 * Stats include call counts, fallback rates, latency, and mode-specific metrics.
 * Requires `decision.run` capability.
 */
export async function getBindingStats(agent: string): Promise<GetBindingStatsResult> {
  try {
    const result = await call.get('huf.ai.decision.api.get_binding_stats', {
      agent,
    });
    return result.message as GetBindingStatsResult;
  } catch (error) {
    handleFrappeError(error, `Error fetching binding stats for agent ${agent}`);
    return { agent, bindings: [] };
  }
}

/** Decision totals a run record carries once decisions were made during it. */
export interface DecisionTotals {
  decision_call_count?: number | null;
  decision_input_tokens?: number | null;
  decision_output_tokens?: number | null;
  decision_cost?: number | null;
}

// -- Policy versions, API access, replay, model/deployment saves (lane L2) ----------------

export interface PolicyVersionInfo {
  name: string;
  version: number;
  status: 'Draft' | 'Published' | 'Retired';
  published_on?: string | null;
  published_by?: string | null;
  is_active: boolean;
  checksum?: string | null;
}

export interface PolicyVersionChange {
  path: string;
  before: unknown;
  after: unknown;
}

export async function listPolicyVersions(
  policy: string
): Promise<{ policy: string; active_version: string | null; versions: PolicyVersionInfo[] }> {
  try {
    const result = await call.get('huf.ai.decision.api.list_policy_versions', { policy });
    return result.message;
  } catch (error) {
    handleFrappeError(error, `Error loading versions for ${policy}`);
    throw error;
  }
}

/** Diff two versions; pass "draft" as `b` to compare against the unpublished draft. */
export async function diffPolicyVersions(
  policy: string,
  a: string,
  b: string
): Promise<PolicyVersionChange[]> {
  try {
    const result = await call.get('huf.ai.decision.api.diff_policy_versions', { policy, a, b });
    return (result.message?.changes ?? []) as PolicyVersionChange[];
  } catch (error) {
    handleFrappeError(error, 'Error comparing versions');
    throw error;
  }
}

/** Pin or roll back the active version. Requires `decision.admin`. */
export async function setActiveVersion(policy: string, version: string): Promise<{ active_version: string }> {
  try {
    const result = await call.post('huf.ai.decision.api.set_active_version', { policy, version });
    return result.message;
  } catch (error) {
    handleFrappeError(error, 'Error changing the active version');
    throw error;
  }
}

/** Toggle external API access for a policy. Requires `decision.admin`. */
export async function setApiAccess(policy: string, allow_api_access: boolean): Promise<{ allow_api_access: boolean }> {
  try {
    const result = await call.post('huf.ai.decision.api.set_api_access', {
      policy,
      allow_api_access: allow_api_access ? 1 : 0,
    });
    return result.message;
  } catch (error) {
    handleFrappeError(error, 'Error changing API access');
    throw error;
  }
}

export interface ReplayResult {
  original_decision_call: string;
  original_policy_version: string;
  target_policy_version: string;
  replay_decision_call: string;
  result: RunDecisionResult;
  limitations?: string[];
}

export async function replayPolicy(params: {
  decision_call: string;
  target_policy_version: string;
}): Promise<ReplayResult> {
  try {
    const result = await call.post('huf.ai.decision.api.replay_policy', params);
    return result.message as ReplayResult;
  } catch (error) {
    handleFrappeError(error, 'Error replaying decision');
    throw error;
  }
}

/** Edit a Decision Model (admin check enforced server-side). */
export async function saveDecisionModel(name: string, values: Record<string, unknown>): Promise<void> {
  try {
    await call.post('huf.ai.decision.api.save_decision_model', { name, values: JSON.stringify(values) });
  } catch (error) {
    handleFrappeError(error, 'Error saving decision model');
    throw error;
  }
}

/** Edit a Decision Deployment (admin check enforced server-side). */
export async function saveDecisionDeployment(name: string, values: Record<string, unknown>): Promise<void> {
  try {
    await call.post('huf.ai.decision.api.save_decision_deployment', { name, values: JSON.stringify(values) });
  } catch (error) {
    handleFrappeError(error, 'Error saving deployment');
    throw error;
  }
}

/** Make a deployment the default for its model; the server clears every other flag on that model. */
export async function setDefaultDeployment(name: string): Promise<void> {
  try {
    await call.post('huf.ai.decision.api.set_default_deployment', { name });
  } catch (error) {
    handleFrappeError(error, 'Error setting default deployment');
    throw error;
  }
}

/** The caller's own decision capabilities and the runtime kill-switch state. */
export async function getDecisionCapabilities(): Promise<DecisionCapabilitiesInfo> {
  const result = await call.get('huf.ai.decision.api.get_decision_capabilities', {});
  return result.message as DecisionCapabilitiesInfo;
}
