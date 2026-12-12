import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import type { TransportInfo } from '@/types/decision.types';

export type CapabilityFlag =
  | 'supports_select'
  | 'supports_judge'
  | 'supports_score'
  | 'supports_parallel_questions'
  | 'supports_probabilities'
  | 'supports_confidence';

export type CapabilityMap = Partial<Record<CapabilityFlag, boolean | number>>;

export type SetupAuthMode = 'needs_key' | 'optional' | 'none';

/** One selectable model in the wizard (contract CatalogEntry plus provider hints). */
export interface SetupEntry {
  key: string;
  label: string;
  vendor: string;
  family: string | null;
  adapter_id: string;
  wire_protocol: string;
  default_base_url: string | null;
  endpoint_path: string;
  provider_model_id: string;
  capabilities: CapabilityMap;
  pricing: Record<string, number> | null;
  docs_url: string | null;
  needs: string[];
  /** needs_key: a key is required; optional: add a key or say none is needed; none: no key is used. */
  auth?: SetupAuthMode;
  enabled?: boolean;
  verification?: string;
  notes?: string | null;
  source: 'builtin' | 'hook' | 'seed';
  provider_brand: string;
  provider_ready: boolean;
  /** AI Provider names of the same brand. */
  providers: string[];
}

/** A decision method (backend adapter) registered by Huf or an installed app. */
export interface SetupBackend {
  adapter_id: string;
  label: string;
  source: 'builtin' | 'hook';
  /** True when the method never calls a provider (no key or web address needed). */
  local: boolean;
}

export interface SetupOverview {
  entries: SetupEntry[];
  transports: TransportInfo[];
  backends: SetupBackend[];
}

export interface CustomModelInput {
  label: string;
  family?: string;
  adapter_id: string;
  wire_protocol: string;
  base_url?: string;
  endpoint_path?: string;
  provider_model_id?: string;
  capabilities: CapabilityMap;
  pricing?: Record<string, number> | null;
  /** Only for entries whose key is optional: 'key' (use one) or 'none' (self-hosted, no key). */
  auth_choice?: 'key' | 'none';
}

export interface SetupTestResult {
  status: 'success' | 'failed' | 'skipped';
  latency_ms: number;
  error_code: string | null;
  message: string;
}

export interface SetupGenericResult {
  decision_model: string;
  deployment: string;
  ai_model: string;
  provider: string | null;
  test: SetupTestResult;
  runtime_enabled: boolean;
}

export interface SetupGenericInput {
  catalog_key?: string;
  custom?: CustomModelInput;
  provider?: string;
  api_key?: string;
}

export async function getSetupOverview(): Promise<SetupOverview> {
  try {
    const result = await call.get('huf.ai.decision.api.setup.get_setup_catalog', { detailed: 1 });
    return result.message as SetupOverview;
  } catch (error) {
    handleFrappeError(error, 'Error loading models to set up');
    throw error;
  }
}

/** Create (or reuse) the model, family and deployment, then run one test call. */
export async function setupGenericDeployment(input: SetupGenericInput): Promise<SetupGenericResult> {
  try {
    const result = await call.post('huf.ai.decision.api.setup.setup_deployment', {
      catalog_key: input.catalog_key,
      custom: input.custom ? JSON.stringify(input.custom) : undefined,
      provider: input.provider,
      api_key: input.api_key,
    });
    return result.message as SetupGenericResult;
  } catch (error) {
    handleFrappeError(error, 'Error setting up the model');
    throw error;
  }
}

/** Re-run the connection test for a deployment that already exists. */
export async function retestSetup(deployment: string): Promise<SetupTestResult> {
  try {
    const result = await call.post('huf.ai.decision.api.setup.retest_setup', { deployment });
    return result.message as SetupTestResult;
  } catch (error) {
    handleFrappeError(error, 'Error testing the connection');
    throw error;
  }
}
