export type ProviderMode = 'API' | 'Local Endpoint' | 'Subscription CLI';

export interface ProviderModeFormFields {
  api_key: string;
  is_local_llm: boolean;
  api_base_url: string;
  provider_mode: ProviderMode;
  subscription_runtime: string;
}

/** New providers start in API mode, so existing flows are unchanged. */
export const PROVIDER_MODE_DEFAULTS = {
  provider_mode: 'API' as ProviderMode,
  subscription_runtime: '',
};

export function providerModeFromDetails(details: { provider_mode?: string | null; subscription_runtime?: string | null }) {
  return {
    provider_mode: (details.provider_mode || 'API') as ProviderMode,
    subscription_runtime: details.subscription_runtime || '',
  };
}

export function validateProviderMode(form: Pick<ProviderModeFormFields, 'provider_mode' | 'is_local_llm' | 'api_base_url' | 'subscription_runtime'>): string | null {
  if (form.provider_mode === 'Subscription CLI') {
    return form.subscription_runtime ? null : 'Select a Subscription Runtime';
  }
  if (form.is_local_llm && !form.api_base_url.trim()) return 'API Base URL is required for local providers';
  return null;
}

/** Provider fields that depend on the mode; subscription providers carry no key or endpoint. */
export function providerModePayload(form: ProviderModeFormFields) {
  const isSubscriptionCli = form.provider_mode === 'Subscription CLI';
  return {
    is_local_llm: isSubscriptionCli ? 0 : form.is_local_llm ? 1 : 0,
    api_base_url: form.api_base_url.trim(),
    provider_mode: form.provider_mode,
    billing_mode: isSubscriptionCli ? ('Subscription' as const) : undefined,
    subscription_runtime: isSubscriptionCli ? form.subscription_runtime : '',
  };
}
