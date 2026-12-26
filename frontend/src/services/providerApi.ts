import type { Filter } from 'frappe-js-sdk/lib/db/types';
import { db, call } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import type { AIProvider, AIModel, EffectivePricing, PriceSource, ProviderPriceSource } from '@/types/agent.types';
import { handleFrappeError } from '@/lib/frappe-error';
import { fetchPaginatedCount } from './utilsApi';

/**
 * Fields needed for model listing pages
 */
const MODEL_LIST_FIELDS = [
  'name',
  'model_name',
  'provider',
  'modalities',
  'use_custom_pricing',
  'price_source',
  'input_cost_per_1m_tokens',
  'output_cost_per_1m_tokens',
  'cached_input_cost_per_1m_tokens',
];

function mapModelListItem(m: Record<string, unknown>): AIModel {
  return {
    name: m.name as string,
    model_name: (m.model_name as string) || (m.name as string),
    provider: m.provider as string,
    modalities: m.modalities as string | undefined,
    use_custom_pricing: m.use_custom_pricing as number | undefined,
    price_source: m.price_source as AIModel['price_source'],
    input_cost_per_1m_tokens: m.input_cost_per_1m_tokens as number | null | undefined,
    output_cost_per_1m_tokens: m.output_cost_per_1m_tokens as number | null | undefined,
    cached_input_cost_per_1m_tokens: m.cached_input_cost_per_1m_tokens as number | null | undefined,
  };
}

/**
 * Build a provider doc name → display name map from provider list
 */
export function buildProviderNameMap(providers: AIProvider[]): Map<string, string> {
  return new Map(providers.map((p) => [p.name, p.provider_name || p.name]));
}

export function resolveProviderName(
  providerId: string | undefined,
  providerMap: Map<string, string>,
): string {
  if (!providerId) return 'Unknown';
  return providerMap.get(providerId) || providerId;
}

export interface GetProvidersParams {
  page?: number;
  limit?: number;
  start?: number;
  search?: string;
}

/**
 * Pagination parameters for fetching models
 */
export interface GetModelsParams {
  page?: number;
  limit?: number;
  start?: number;
  search?: string;
  provider?: string;
  modality?: string;
  /** Admin lists only: also return models the catalog sync disabled. */
  includeDisabled?: boolean;
}

/**
 * Paginated response for models
 */
export interface PaginatedModelsResponse {
  items: AIModel[];
  hasMore: boolean;
  total?: number;
}

/**
 * Paginated response for providers
 */
export interface PaginatedProvidersResponse {
  items: AIProvider[];
  hasMore: boolean;
  total?: number;
}

/**
 * Fetch AI Providers from Frappe
 * Supports pagination and search
 */
export async function getProviders(
  params?: GetProvidersParams
): Promise<PaginatedProvidersResponse | AIProvider[]> {
  try {
    // Backward compatibility: if no params, return array (old API)
    if (!params) {
      const providers = await db.getDocList(doctype['AI Provider'], {
        fields: ['name', 'provider_name', 'provider_brand', 'is_local_llm', 'api_base_url'],
        limit: 1000,
      });
      return providers.map((p: Record<string, unknown>) => ({
        name: p.name as string,
        provider_name: (p.provider_name as string) || (p.name as string),
        provider_brand: p.provider_brand as string | undefined,
        is_local_llm: p.is_local_llm as number | undefined,
        api_base_url: p.api_base_url as string | undefined,
      })) as AIProvider[];
    }

    const {
      page = 1,
      limit = 10,
      start = (page - 1) * limit,
      search,
    } = params;

    // Build filters
    const filters: Filter<Record<string, unknown>>[] = [];

    // Build search filters if provided
    if (search && search.trim()) {
      filters.push(['provider_name', 'like', `%${search.trim()}%`]);
    }

    // Fetch data
    const providers = await db.getDocList(doctype['AI Provider'], {
      fields: ['name', 'provider_name', 'provider_brand', 'is_local_llm', 'api_base_url'],
      filters: filters.length > 0 ? filters : undefined,
      limit: limit + 1, // Fetch one extra to check if there's more
      ...(start > 0 && { limit_start: start }), // Only include if start > 0
      orderBy: { field: 'provider_name', order: 'asc' },
    });

    const mappedProviders = providers.map((p: Record<string, unknown>) => ({
      name: p.name as string,
      provider_name: (p.provider_name as string) || (p.name as string),
      provider_brand: p.provider_brand as string | undefined,
      is_local_llm: p.is_local_llm as number | undefined,
      api_base_url: p.api_base_url as string | undefined,
    })) as AIProvider[];

    const hasMore = mappedProviders.length > limit;
    const items = hasMore ? mappedProviders.slice(0, limit) : mappedProviders;

    const total = await fetchPaginatedCount(
      page,
      items.length,
      doctype['AI Provider'],
      filters
    );

    return {
      items,
      hasMore,
      total,
    };
  } catch (error) {
    handleFrappeError(error, 'Error fetching providers');
    return {
      items: [],
      hasMore: false,
      total: 0,
    };
  }
}

/**
 * AI Provider document from Frappe
 */
export interface AIProviderDoc {
  name: string;
  provider_name: string;
  api_key?: string;
  provider_brand?: string;
  is_local_llm?: number;
  api_base_url?: string;
  provider_mode?: 'API' | 'Local Endpoint' | 'Subscription CLI';
  billing_mode?: 'API' | 'Subscription' | 'Local' | 'Unknown';
  subscription_runtime?: string;
  price_source?: ProviderPriceSource;
}

/**
 * Fetch a single AI Provider by name
 */
export async function getProvider(name: string): Promise<AIProviderDoc> {
  try {
    const provider = await db.getDoc(doctype['AI Provider'], name);
    return provider as AIProviderDoc;
  } catch (error) {
    handleFrappeError(error, `Error fetching provider ${name}`);
  }
}

/**
 * Create a new AI Provider document
 */
export async function createProvider(data: Partial<AIProviderDoc>): Promise<AIProviderDoc> {
  try {
    const newProvider = await db.createDoc(doctype['AI Provider'], data);
    return newProvider as AIProviderDoc;
  } catch (error) {
    handleFrappeError(error, 'Error creating provider');
  }
}

/**
 * Update an AI Provider document
 */
export async function updateProvider(name: string, data: Partial<AIProviderDoc>): Promise<AIProviderDoc> {
  try {
    await db.updateDoc(doctype['AI Provider'], name, data);
    const updatedProvider = await db.getDoc(doctype['AI Provider'], name);
    return updatedProvider as AIProviderDoc;
  } catch (error) {
    handleFrappeError(error, `Error updating provider ${name}`);
  }
}

/**
 * Delete an AI Provider document
 */
export async function deleteProvider(name: string): Promise<void> {
  try {
    await db.deleteDoc(doctype['AI Provider'], name);
  } catch (error) {
    handleFrappeError(error, `Error deleting provider ${name}`);
  }
}

/**
 * Result of probing a single linked AI Model on a provider
 */
export interface ProviderConnectionModelResult {
  name: string;
  ok: boolean;
  capabilities: string[];
  error: string | null;
}

/**
 * Result of the Test Connection probe for a provider
 */
export interface ProviderConnectionTestResult {
  provider: { ok: boolean; error: string | null };
  models: ProviderConnectionModelResult[];
}

/**
 * Unsaved provider settings to probe instead of the stored ones. The provider
 * form can never read back the saved API key, so a key the user just typed has
 * to be sent explicitly or it would not be the thing under test.
 */
export interface ProviderConnectionTestOverrides {
  api_key?: string;
  api_base_url?: string;
  provider_brand?: string;
  is_local_llm?: 0 | 1;
}

/**
 * Probe a provider endpoint and its linked AI Models (Test Connection)
 */
export async function testProviderConnection(
  providerName: string,
  overrides?: ProviderConnectionTestOverrides,
): Promise<ProviderConnectionTestResult> {
  try {
    const response = (await call.post('huf.ai.local_runtime.test_provider_connection', {
      provider_name: providerName,
      ...overrides,
    })) as { message?: ProviderConnectionTestResult };
    return response?.message as ProviderConnectionTestResult;
  } catch (error) {
    handleFrappeError(error, `Error testing connection for provider ${providerName}`);
  }
}

/**
 * Fetch AI Models from Frappe
 * Supports pagination, search, and provider filtering
 */
export async function getModels(): Promise<AIModel[]>;
export async function getModels(providerId: string): Promise<AIModel[]>;
export async function getModels(params: GetModelsParams): Promise<PaginatedModelsResponse>;
export async function getModels(
  params?: GetModelsParams | string
): Promise<PaginatedModelsResponse | AIModel[]> {
  try {
    // Backward compatibility: if params is a string, it's a providerId
    if (typeof params === 'string' || !params) {
      const providerId = typeof params === 'string' ? params : undefined;
      const models = await db.getDocList(doctype['AI Model'], {
        fields: MODEL_LIST_FIELDS,
        filters: providerId
          ? [['provider', '=', providerId], ['disabled', '=', 0]]
          : [['disabled', '=', 0]],
        limit: 1000,
      });
      return models.map((m: Record<string, unknown>) => mapModelListItem(m));
    }

    const {
      page = 1,
      limit = 10,
      start = (page - 1) * limit,
      search,
      provider,
      modality,
      includeDisabled = false,
    } = params;

    // Build filters (models disabled by the catalog sync stay out of pickers and counts)
    const filters: Filter<Record<string, unknown>>[] = [];
    if (!includeDisabled) filters.push(['disabled', '=', 0]);

    if (search && search.trim()) {
      filters.push(['model_name', 'like', `%${search.trim()}%`]);
    }

    if (provider) {
      filters.push(['provider', '=', provider]);
    }

    if (modality && modality.trim()) {
      const wanted = modality.trim();
      if (wanted === 'Text') {
        // Chat pickers: legacy rows with no modality are text models, so only
        // exclude Decision-only rows instead of requiring an explicit 'Text'.
        filters.push(['modalities', 'not in', ['Decision']]);
      } else {
        filters.push(['modalities', 'like', `%${wanted}%`]);
      }
    }

    // Fetch data
    const models = await db.getDocList(doctype['AI Model'], {
      fields: MODEL_LIST_FIELDS,
      filters: filters.length > 0 ? filters : undefined,
      limit: limit + 1,
      ...(start > 0 && { limit_start: start }),
      orderBy: { field: 'model_name', order: 'asc' },
    });

    const mappedModels = models.map((m: Record<string, unknown>) => mapModelListItem(m));

    const hasMore = mappedModels.length > limit;
    const items = hasMore ? mappedModels.slice(0, limit) : mappedModels;

    const total = await fetchPaginatedCount(
      page,
      items.length,
      doctype['AI Model'],
      filters
    );

    return {
      items,
      hasMore,
      total,
    };
  } catch (error) {
    handleFrappeError(error, 'Error fetching models');
    return {
      items: [],
      hasMore: false,
      total: 0,
    };
  }
}

/**
 * AI Model document from Frappe
 */
export interface AIModelDoc {
  name: string;
  model_name: string;
  provider: string;
  modalities?: string;
  use_custom_pricing?: number;
  price_source?: PriceSource;
  input_cost_per_1m_tokens?: number | null;
  output_cost_per_1m_tokens?: number | null;
  cached_input_cost_per_1m_tokens?: number | null;
  cached_input_write_cost_per_1m_tokens?: number | null;
  disable_ask_user?: number;
  disable_rich_elements?: number;
  disable_document_artifacts?: number;
}

/**
 * Fetch a single AI Model by name
 */
export async function getModel(name: string): Promise<AIModelDoc> {
  try {
    const model = await db.getDoc(doctype['AI Model'], name);
    return model as AIModelDoc;
  } catch (error) {
    handleFrappeError(error, `Error fetching model ${name}`);
  }
}

/**
 * Create a new AI Model document
 */
export async function createModel(data: Partial<AIModelDoc>): Promise<AIModelDoc> {
  try {
    const newModel = await db.createDoc(doctype['AI Model'], data);
    return newModel as AIModelDoc;
  } catch (error) {
    handleFrappeError(error, 'Error creating model');
  }
}

/**
 * Update an AI Model document
 */
export async function updateModel(name: string, data: Partial<AIModelDoc>): Promise<AIModelDoc> {
  try {
    await db.updateDoc(doctype['AI Model'], name, data);
    const updatedModel = await db.getDoc(doctype['AI Model'], name);
    return updatedModel as AIModelDoc;
  } catch (error) {
    handleFrappeError(error, `Error updating model ${name}`);
  }
}

/**
 * Delete an AI Model document
 */
export async function deleteModel(name: string): Promise<void> {
  try {
    await db.deleteDoc(doctype['AI Model'], name);
  } catch (error) {
    handleFrappeError(error, `Error deleting model ${name}`);
  }
}

/**
 * Fetch modality options from AI Model DocType definition
 */
export async function getModalityOptions(): Promise<string[]> {
  try {
    const docType = await db.getDoc('DocType', doctype['AI Model']);
    const modalitiesField = (docType as { fields?: Array<{ fieldname?: string; options?: string }> }).fields?.find(
      (f) => f.fieldname === 'modalities'
    );
    if (modalitiesField && modalitiesField.options) {
      return modalitiesField.options.split('\n').filter((opt: string) => opt.trim().length > 0);
    }
    return [];
  } catch (error) {
    console.error('Error fetching modality options:', error);
    return ['Text', 'Image', 'Text-to-Speech', 'Transcription', 'Embeddings']; // Fallback
  }
}

/**
 * Resolve the price actually used for a model (custom override, genai-prices list, LiteLLM table, local, or none).
 */
export async function getEffectivePricing(modelName: string): Promise<EffectivePricing> {
  try {
    const response = (await call.post('huf.huf.doctype.ai_model.ai_model.get_effective_pricing', {
      model_name: modelName,
    })) as { message?: EffectivePricing };
    return response?.message as EffectivePricing;
  } catch (error) {
    handleFrappeError(error, `Error fetching effective pricing for ${modelName}`);
  }
}

export type PriceSyncResult = {
  ok: boolean;
  status: string;
  last_synced_at?: string | null;
  model_count?: number | null;
  stale?: boolean;
  /** True only when both genai-prices and models.dev synced (``ok`` mirrors genai-prices). */
  combined_ok?: boolean;
  genai?: { ok: boolean; status: string };
  modelsdev?: { ok: boolean; status: string };
};

/** Refresh the genai-prices and models.dev lists now (System Manager only). */
export async function syncPricesNow(): Promise<PriceSyncResult> {
  try {
    const response = (await call.post('huf.ai.price_sync.sync_prices_now')) as { message?: PriceSyncResult };
    return response?.message as PriceSyncResult;
  } catch (error) {
    handleFrappeError(error, 'Error syncing the price list');
  }
}
