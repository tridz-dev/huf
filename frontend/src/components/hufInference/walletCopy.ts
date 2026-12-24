/** Copy, fee and constants for the HUF Wallet flow. Tests assert against these keys. */
export const WALLET_COPY = {
  brand: "HUF Wallet",
  nav_ai: "AI",
  nav_ai_tag: "Wallet",
  landing_title: "One wallet.\nEvery leading model.",
  landing_sub: "Add credit once and use the best models across HUF. No API keys, no subscriptions, no surprises.",
  landing_cta: "Set up HUF Wallet",
  landing_hint: "{recommended} recommended · add credit from {min} · pay only for what you use",
  landing_hint_nomin: "{recommended} recommended · pay only for what you use",
  feature_models_title: "One wallet, many models",
  feature_models_body: "OpenAI, Anthropic, DeepSeek, GLM, Kimi and more from one balance.",
  feature_payg_title: "Pay as you go",
  feature_payg_body: "No subscriptions. You only pay for what your agents use.",
  feature_nokeys_title: "No API keys to manage",
  feature_nokeys_body: "Nothing to create, paste or rotate with each provider.",
  feature_everywhere_title: "Use it everywhere",
  feature_everywhere_body: "Agents, chat, flows and workflows all draw from the same wallet.",
  how_title: "How it works",
  how_1_title: "Enter your email",
  how_1_body: "Confirm with a 6-digit code.",
  how_2_title: "Add credit",
  how_2_body: "{recommended} recommended, from {min}.",
  how_2_body_nomin: "{recommended} recommended.",
  how_3_title: "Start building",
  how_3_body: "Pick any model and go.",
  own_keys_prompt: "Prefer your own API keys?",
  own_keys_link: "Add them here",
  terms: "By continuing you agree to the HUF Wallet Terms.",
  validity: "Credit is valid 12 months and is not withdrawable.",
  promo_title: "One wallet for every model",
  promo_body: "Use OpenAI, Anthropic, DeepSeek, GLM and Kimi models with a single HUF Wallet. No API keys to manage.",
  promo_cta: "Start with {amount} credit",
  change_amount: "Change amount at checkout",
  use_own_key: "Use your own API key",
  empty_title: "Add credit to continue",
  empty_body: "Your HUF Wallet is empty. One top-up works across every model.",
  empty_cta: "Add {amount} credit",
  step_account: "Account",
  step_payment: "Payment",
  step_of: "Step {n} of {total}",
  setup_title: "Set up your wallet",
  setup_sub: "Add your email and a starting amount.",
  email_label: "Email",
  amount_label: "Amount",
  amount_other: "Other",
  amount_recommended: "Recommended",
  amount_min_error: "Minimum is {min}.",
  receive_credit: "You will receive {credit} in credit",
  fee_breakdown: "Credit {credit} + processing fee {fee} = {total}",
  fee_not_refunded: "The processing fee is not refunded.",
  gst_note: "{amount} + {gst} GST",
  gst_note_inr: "{amount} + {gst} GST, charged as about {inr} in INR",
  continue: "Continue",
  setup_footnote: "Prepaid, no subscription. Pay only for what your agents use.",
  code_title: "Check your email",
  code_sub: "Enter the 6-digit code sent to {email}.",
  code_change: "Change",
  verification_code: "Verification code",
  code_expiry: "The code expires in 10 minutes.",
  code_payment_note: "After you confirm, payment opens for {amount} (credit plus processing fee) + {gst} GST.",
  code_payment_note_inr: "After you confirm, payment opens for {amount} (credit plus processing fee) + {gst} GST, about {inr} in INR.",
  code_payment_note_plain: "After you confirm, secure payment opens for the amount you chose.",
  resend: "Resend code",
  resend_in: "Resend in {time}",
  verified: "Verified",
  opening_payment: "Opening secure payment...",
  confirming: "Confirming payment...",
  payment_retry_note: "Payment was not completed. You can try again.",
  payment_retry_cta: "Try payment again",
  link_pending: "Finish payment in the new tab. This window updates when your credit arrives.",
  credit_delayed: "Payment received. Your credit will appear in a moment.",
  toast_ready: "HUF Wallet ready · {credit} credit",
  toast_topup: "Added {credit} credit",
  topup_title: "Add credit",
  topup_sub: "One top-up works across every model.",
  topup_cta: "Continue to payment",
  balance_label: "HUF Wallet balance",
  recharge: "Recharge",
  usage_view_all: "View all usage",
  chip_empty: "Add credit",
  terms_link: "Terms",
  terms_prefix: "By continuing you agree to the HUF Wallet",
  recent_usage_empty: "No usage yet. Spend shows up here once an agent uses your wallet.",
  spend_empty_note: "No spend yet this month.",
  own_keys_crumb: "Own API keys",
  picker_model_count_one: "1 model",
  picker_search_models: "Search models...",
  receipts: "Receipts",
  active: "Active",
  spend_month: "Spend this month",
  spend_of: "of {added} added · {agents} agents",
  models_included: "Models included",
  models_meta: "{n} models · all billed from your wallet",
  recent_usage: "Recent usage by agent",
  usage_other_agent: "Other / direct API",
  last_7_days: "Last 7 days",
  manage_wallet: "Manage wallet & receipts",
  own_keys_title: "Own API keys",
  own_keys_heading: "Your own API keys",
  own_keys_sub: "Bring your own account and bill with each provider. Fully supported.",
  own_keys_callout: "Rather not manage keys? One HUF Wallet covers all these models.",
  own_keys_try: "Try it",
  model_ready: "Ready",
  via_wallet: "via HUF Wallet · default",
  change_model: "Change model",
  model_source: "Model source",
  model: "Model",
  picker_group_wallet: "HUF Wallet",
  picker_default: "Default",
  picker_left: "{balance} left",
  picker_group_byok: "Your own API keys",
  picker_models_count: "{n} models",
  picker_add_key_prompt: "Need another provider?",
  picker_add_key: "Add your own key",
  choose_model_hint: "Choose a model to create the agent",
  low_balance: "Low balance",
} as const;

export type WalletCopyKey = keyof typeof WALLET_COPY;

/** Fill `{name}` placeholders of a copy template. Unknown vars are left as-is. */
export function fmt(key: WalletCopyKey, vars: Record<string, string | number> = {}): string {
  return WALLET_COPY[key].replace(/\{(\w+)\}/g, (m, name: string) =>
    name in vars ? String(vars[name]) : m,
  );
}

/**
 * Recharge fee terms from the gateway (GET /v1/pricing/recharge through the huf.ai backend). No value is
 * kept in this app: while the terms are unavailable the preview is hidden, never guessed. The gateway is the
 * source of truth: the order response carries the exact `fee_usd_micros` and `credit_usd_micros`.
 */
export interface RechargeTerms {
  fee_bps: number;
  fee_fixed_micros: number;
  min_recharge_micros: number;
  gst_bps: number;
  /** INR per USD x 1e6 in effect, spread included, for display only. Absent when the gateway does not send it. */
  fx_inr_per_usd_micros?: number;
}

/** The customer receives the full amount chosen; the fee is added on top. */
export const creditFor = (usd: number) => usd;
/** Processing fee in USD for a credit amount: the percentage part rounded up to a micro-USD, plus the fixed part. */
export const feeFor = (usd: number, terms: RechargeTerms): number => {
  const creditMicros = Math.round(usd * 1_000_000);
  const feeMicros = Math.ceil((creditMicros * terms.fee_bps) / 10_000) + terms.fee_fixed_micros;
  return feeMicros / 1_000_000;
};
/** What the customer pays in USD before GST: credit plus fee. */
export const totalFor = (usd: number, terms: RechargeTerms): number =>
  Math.round((usd + feeFor(usd, terms)) * 100) / 100;

export const formatUsd = (n: number): string => `$${n.toFixed(2)}`;

/** Minimum recharge in USD from the terms; 0 (no client-side minimum, the gateway enforces it) while they are unavailable. */
export const minRechargeUsd = (terms: RechargeTerms | null): number =>
  terms ? terms.min_recharge_micros / 1_000_000 : 0;
export const DEFAULT_RECHARGE_USD = 10;
export const RECHARGE_PRESETS = [5, 10, 25] as const;

export const DEFAULT_WALLET_MODEL = 'claude-sonnet-5-5';

export const MODEL_HINTS: Record<string, string> = {
  'claude-opus-5-5': 'Most capable',
  'claude-haiku-5-5': 'Fastest',
  'claude-haiku-4-5': 'Fastest',
  'deepseek-flash': 'Low cost',
  'deepseek-v4': 'Low cost',
};

/** `anthropic/claude-haiku-5-5` -> `claude-haiku-5-5`. */
export const bareModelId = (id: string): string => id.split('/').pop() ?? id;

export const modelHint = (id: string): string | undefined => MODEL_HINTS[bareModelId(id)];

/**
 * The wallet default: DEFAULT_WALLET_MODEL when the catalogue has it (matched on the bare id,
 * the catalogue prefixes ids with the vendor), else the first model.
 */
export function pickWalletDefault<T extends { name: string }>(models: T[]): T | undefined {
  return models.find((m) => bareModelId(m.name) === DEFAULT_WALLET_MODEL) ?? models[0];
}

/** "1 model", "5 models". */
export const modelsCount = (n: number): string =>
  n === 1 ? WALLET_COPY.picker_model_count_one : fmt('picker_models_count', { n });

/**
 * INR hint for a total in USD (credit plus fee), GST included, from the gateway's rate. Display only: the real
 * charge is fixed by the order at checkout. Null when the gateway sends no rate.
 */
export const approxInr = (usd: number, terms: RechargeTerms): string | null =>
  terms.fx_inr_per_usd_micros && terms.fx_inr_per_usd_micros > 0
    ? `\u20b9${Math.round((usd * terms.fx_inr_per_usd_micros * (1 + terms.gst_bps / 10_000)) / 1_000_000).toLocaleString('en-IN')}`
    : null;

/** 1800 -> "18%", 250 -> "2.5%". */
export const gstLabel = (terms: RechargeTerms): string => `${Number((terms.gst_bps / 100).toFixed(2))}%`;

/** "Credit $10.00 + processing fee $0.80 = $10.80" for a chosen credit amount. */
export const feeBreakdown = (credit: number, terms: RechargeTerms | null): string | null =>
  terms
    ? fmt('fee_breakdown', {
        credit: formatUsd(credit),
        fee: formatUsd(feeFor(credit, terms)),
        total: formatUsd(totalFor(credit, terms)),
      })
    : null;

/** Price disclosure shown before payment opens: total (credit plus fee), GST and the INR amount that will be charged. */
export const gstNote = (credit: number, terms: RechargeTerms | null): string | null =>
  terms ? priced('gst_note', credit, terms) : null;

const priced = (key: 'gst_note' | 'code_payment_note', credit: number, terms: RechargeTerms): string => {
  const total = totalFor(credit, terms);
  const inr = approxInr(total, terms);
  const vars = { amount: formatUsd(total), gst: gstLabel(terms) };
  return inr ? fmt(`${key}_inr`, { ...vars, inr }) : fmt(key, vars);
};

/** Note on the code step: the priced version when terms are known, else one with no numbers. */
export const paymentNote = (credit: number, terms: RechargeTerms | null): string =>
  terms ? priced('code_payment_note', credit, terms) : WALLET_COPY.code_payment_note_plain;

export const HUF_PROVIDER_NAME = 'HUF Inference';
export const LOW_BALANCE_USD = 2;

/** Placeholder target for the Terms link; the owner must confirm the real URL. */
export const WALLET_TERMS_URL = 'https://huf.ai/terms';

/** Usage grouped by agent: unnamed requests (direct API calls) share one labelled row; zero-cost unnamed rows are dropped. */
export function agentUsageRows<T extends { key: string; charge_usd_micros: number }>(rows: T[]): T[] {
  const named = rows.filter((r) => r.key && r.key.trim());
  const unnamed = rows.filter((r) => !(r.key && r.key.trim()));
  const total = unnamed.reduce((sum, r) => sum + r.charge_usd_micros, 0);
  if (unnamed.length === 0 || total <= 0) return named;
  return [...named, { ...unnamed[0], key: WALLET_COPY.usage_other_agent, charge_usd_micros: total }];
}
