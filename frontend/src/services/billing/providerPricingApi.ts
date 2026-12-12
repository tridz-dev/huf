import { db } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import { doctype } from '@/data/doctypes';

export type AgreementType = 'None' | 'Percent' | 'Negotiated rates';

export interface DiscountRow {
  name?: string;
  ai_model?: string | null;
  discount_type: 'Percent' | 'Negotiated rates';
  percent?: number | null;
  input_per_1m?: number | null;
  output_per_1m?: number | null;
  cached_input_per_1m?: number | null;
  cache_write_per_1m?: number | null;
  valid_from?: string | null;
  valid_to?: string | null;
}

export interface PricingAgreement {
  discount_type: AgreementType;
  discount_percent?: number | null;
  valid_from?: string | null;
  valid_to?: string | null;
  apply_discount_to_provider_reported?: 0 | 1;
  committed_use_note?: string | null;
  discounts: DiscountRow[];
}

const FIELDS: Array<keyof PricingAgreement> = [
  'discount_type', 'discount_percent', 'valid_from', 'valid_to',
  'apply_discount_to_provider_reported', 'committed_use_note', 'discounts',
];

export async function getPricingAgreement(provider: string): Promise<PricingAgreement> {
  try {
    const doc = (await db.getDoc(doctype['AI Provider'], provider)) as Partial<PricingAgreement>;
    const out: Record<string, unknown> = {};
    FIELDS.forEach((f) => (out[f] = doc[f]));
    return {
      ...(out as unknown as PricingAgreement),
      discount_type: (doc.discount_type as AgreementType) || 'None',
      discounts: doc.discounts ?? [],
    };
  } catch (error) {
    handleFrappeError(error, `Error fetching pricing agreement for ${provider}`);
  }
}

export async function savePricingAgreement(provider: string, data: PricingAgreement): Promise<void> {
  try {
    await db.updateDoc(doctype['AI Provider'], provider, { ...data });
  } catch (error) {
    handleFrappeError(error, `Error saving pricing agreement for ${provider}`);
  }
}

/** Names of the AI Models that belong to a provider, for the per-model discount rows. */
export async function getProviderModelNames(provider: string): Promise<string[]> {
  try {
    const rows = await db.getDocList(doctype['AI Model'], {
      fields: ['name'],
      filters: [['provider', '=', provider]],
      limit: 200,
    });
    return (rows as Array<{ name: string }>).map((r) => r.name);
  } catch (error) {
    handleFrappeError(error, `Error fetching models for ${provider}`);
  }
}
