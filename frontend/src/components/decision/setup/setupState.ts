import type { TransportInfo } from '@/types/decision.types';
import type {
  CapabilityFlag,
  SetupBackend,
  SetupAuthMode,
  SetupEntry,
  SetupGenericInput,
} from '@/services/decision/decisionSetupApi';

export const CAPABILITY_FLAGS: Array<{ flag: CapabilityFlag; label: string; hint: string }> = [
  { flag: 'supports_select', label: 'Choose one option', hint: 'Pick the best answer from a list.' },
  { flag: 'supports_judge', label: 'Yes or no', hint: 'Answer a question with yes or no.' },
  { flag: 'supports_score', label: 'Score', hint: 'Give a number on a scale.' },
  { flag: 'supports_parallel_questions', label: 'Several questions at once', hint: 'Answer many questions in one call.' },
  { flag: 'supports_probabilities', label: 'Probabilities', hint: 'Return how likely each option is.' },
  { flag: 'supports_confidence', label: 'Confidence', hint: 'Return how sure the model is.' },
];

export const WIZARD_STEPS = ['Choose', 'Connect', 'Abilities', 'Test', 'Done'] as const;
export type WizardStep = 0 | 1 | 2 | 3 | 4;

export interface WizardDraft {
  /** Catalog key, or `backend:<adapter>` for a decision method with no catalog entry. */
  entryKey: string;
  catalogKey: string | null;
  label: string;
  family: string;
  adapterId: string;
  wireProtocol: string;
  baseUrl: string;
  endpointPath: string;
  modelId: string;
  /** Existing AI Provider name, or '' to add a key. */
  provider: string;
  apiKey: string;
  /** Method runs inside Huf: no provider, key or address. */
  local: boolean;
  /** What the catalog says about keys for this model. */
  auth: SetupAuthMode;
  /** The user's answer for an optional-key model: add a key, or no key needed. '' = not chosen yet. */
  authChoice: '' | 'key' | 'none';
  needsBaseUrl: boolean;
  capabilities: Record<CapabilityFlag, boolean>;
}

const DEFAULT_CAPS: Record<CapabilityFlag, boolean> = {
  supports_select: true,
  supports_judge: true,
  supports_score: true,
  supports_parallel_questions: true,
  supports_probabilities: false,
  supports_confidence: false,
};

function capsFrom(entryCaps: SetupEntry['capabilities']): Record<CapabilityFlag, boolean> {
  const out = { ...DEFAULT_CAPS };
  for (const flag of Object.keys(DEFAULT_CAPS) as CapabilityFlag[]) {
    if (flag in entryCaps) out[flag] = Boolean(entryCaps[flag]);
  }
  return out;
}

function initialChoice(auth: SetupAuthMode, hasProvider: boolean): WizardDraft['authChoice'] {
  if (auth === 'none') return 'none';
  if (auth === 'needs_key' || hasProvider) return 'key';
  return '';
}

/** True when a key is stored or reused for this model. */
export const usesKey = (d: WizardDraft): boolean => !d.local && d.auth !== 'none' && d.authChoice === 'key';

export function draftFromEntry(entry: SetupEntry): WizardDraft {
  const needs = entry.needs ?? [];
  const auth: SetupAuthMode = entry.auth ?? (needs.includes('api_key') ? 'needs_key' : 'none');
  return {
    entryKey: entry.key,
    catalogKey: entry.key,
    label: entry.key.startsWith('custom/') ? '' : entry.label,
    family: entry.family ?? '',
    adapterId: entry.adapter_id,
    wireProtocol: entry.wire_protocol,
    baseUrl: entry.default_base_url ?? '',
    endpointPath: entry.endpoint_path,
    modelId: entry.provider_model_id,
    provider: entry.providers.length === 1 ? entry.providers[0] : '',
    apiKey: '',
    local: false,
    auth,
    authChoice: initialChoice(auth, entry.providers.length === 1),
    needsBaseUrl: needs.includes('base_url'),
    capabilities: capsFrom(entry.capabilities),
  };
}

export function draftFromBackend(backend: SetupBackend): WizardDraft {
  return {
    entryKey: `backend:${backend.adapter_id}`,
    catalogKey: null,
    label: backend.label,
    family: backend.label,
    adapterId: backend.adapter_id,
    wireProtocol: '',
    baseUrl: '',
    endpointPath: '',
    modelId: '',
    provider: '',
    apiKey: '',
    local: backend.local,
    auth: backend.local ? 'none' : 'needs_key',
    authChoice: backend.local ? 'none' : 'key',
    needsBaseUrl: false,
    capabilities: { ...DEFAULT_CAPS },
  };
}

export type DraftErrors = Partial<Record<keyof WizardDraft, string>>;

export function validateConnect(draft: WizardDraft, transports: TransportInfo[], providerHasKey: boolean): DraftErrors {
  const errors: DraftErrors = {};
  if (!draft.label.trim()) errors.label = 'Give the model a name.';
  if (draft.local) return errors;
  if (!draft.modelId.trim()) errors.modelId = 'Enter the model id the provider expects.';
  const transport = transports.find((t) => t.id === draft.wireProtocol);
  if (!draft.wireProtocol) errors.wireProtocol = 'Choose a wire protocol.';
  else if (!transport) errors.wireProtocol = 'This wire protocol is not installed on this site.';
  else if (!transport.available) errors.wireProtocol = transport.unavailable_reason || 'This wire protocol is not available right now.';
  if (draft.endpointPath.trim() && !cleanEndpointPath(draft.endpointPath).startsWith('/')) errors.endpointPath = 'The path must start with /.';
  if (draft.needsBaseUrl && !draft.baseUrl.trim()) errors.baseUrl = 'Enter the provider web address.';
  else if (draft.baseUrl.trim() && !/^https?:\/\//i.test(cleanBaseUrl(draft.baseUrl))) errors.baseUrl = 'The address must start with https:// or http://.';
  if (draft.auth === 'optional' && !draft.authChoice) errors.authChoice = 'Choose: add an API key, or no key needed.';
  if (usesKey(draft) && !draft.apiKey.trim() && !providerHasKey) errors.apiKey = 'Add an API key, or pick a provider that already has one.';
  return errors;
}

export function validateAbilities(draft: WizardDraft): DraftErrors {
  const errors: DraftErrors = {};
  if (!draft.adapterId) errors.adapterId = 'Choose how decisions are computed.';
  const kinds = draft.capabilities.supports_select || draft.capabilities.supports_judge || draft.capabilities.supports_score;
  if (!kinds) errors.capabilities = 'Turn on at least one kind of question.';
  return errors;
}

export function buildSetupInput(draft: WizardDraft): SetupGenericInput {
  const input: SetupGenericInput = {
    custom: {
      label: draft.label.trim(),
      family: draft.family.trim() || undefined,
      adapter_id: draft.adapterId,
      wire_protocol: draft.local ? '' : draft.wireProtocol,
      base_url: cleanBaseUrl(draft.baseUrl) || undefined,
      endpoint_path: cleanEndpointPath(draft.endpointPath) || undefined,
      provider_model_id: draft.modelId.trim() || undefined,
      capabilities: { ...draft.capabilities },
    },
  };
  if (draft.catalogKey) input.catalog_key = draft.catalogKey;
  if (input.custom && draft.auth === 'optional' && draft.authChoice) input.custom.auth_choice = draft.authChoice;
  if (usesKey(draft) && draft.provider) input.provider = draft.provider;
  if (usesKey(draft) && draft.apiKey.trim()) input.api_key = draft.apiKey.trim();
  return input;
}

export function searchEntries(entries: SetupEntry[], query: string): SetupEntry[] {
  const q = query.trim().toLowerCase();
  if (!q) return entries;
  return entries.filter((e) => `${e.label} ${e.vendor} ${e.family ?? ''} ${e.provider_model_id}`.toLowerCase().includes(q));
}

const FRIENDLY_ADAPTERS: Record<string, string> = { jev_system_one: 'Jev System One', structured_llm: 'Structured language model' };

/** Plain-language name for a decision method id (never the raw id). */
export function adapterLabel(adapterId: string, backends: SetupBackend[]): string {
  const known = backends.find((b) => b.adapter_id === adapterId)?.label;
  return FRIENDLY_ADAPTERS[adapterId] ?? known ?? adapterId.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

/**
 * The "Decision method" shown on review. Every catalog entry runs on the same adapter, so naming the adapter
 * would read "Jev System One" for a LiteLLM or OpenAI model. A remote model shows the catalog label of its wire
 * protocol; only a System One protocol (or a method with no protocol) falls back to the adapter name.
 */
export function methodLabel(draft: WizardDraft, backends: SetupBackend[], protocolLabel: string): string {
  const isSystemOne = /^system_?one$/i.test(draft.wireProtocol);
  if (!draft.local && draft.wireProtocol && !isSystemOne && protocolLabel) return protocolLabel;
  return adapterLabel(draft.adapterId, backends);
}

/** Address typed into the wizard, cleaned for saving and review: no spaces, no trailing slash. */
export const cleanBaseUrl = (value: string): string => value.trim().replace(/\/+$/, '');

/** Endpoint path cleaned the same way: no spaces, one leading slash handled by validation. */
export const cleanEndpointPath = (value: string): string => value.trim().replace(/\/{2,}/g, '/');

/** Plain-language server error for the review step, with no ids or codes. */
export function plainError(message: string): string {
  const text = message.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  if (/api key/i.test(text)) return 'The provider needs an API key. Go back to Connect and add one.';
  return text && !/^[A-Z_]{6,}$/.test(text) ? text : 'Huf could not save this model. Check the details and try again.';
}
