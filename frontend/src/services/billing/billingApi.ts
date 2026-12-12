import { call, db } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import { doctype } from '@/data/doctypes';

export interface BillingAccountStatus {
  name: string;
  provider: string;
  billing_api: string;
  enabled: 0 | 1 | boolean;
  last_synced_at: string | null;
  last_sync_status: string | null;
  last_sync_error: string | null;
}

export interface ReconciliationRow {
  date: string | null;
  model: string | null;
  estimated_net: number;
  estimated_list: number;
  billed: number;
  runs: number;
  mapped: boolean | number;
  variance: number;
  variance_pct: number | null;
}

export interface ReconciliationTotals {
  estimated_net: number;
  estimated_list: number;
  billed: number;
  variance: number;
  variance_pct: number | null;
}

export interface ReconciliationCoverage {
  billed_mapped_share: number | null;
  estimated_in_synced_days_share: number | null;
  synced_days: number;
  unmapped_models: Array<{ model: string; billed: number }>;
}

export interface CalibrationHint {
  model: string;
  percent: number;
  direction: 'under' | 'over';
  days: number;
  message: string;
}

export type ReconciliationGroupBy = 'day_model' | 'model' | 'day';

export type BillingReconciliation =
  | { enabled: false; accounts: BillingAccountStatus[] }
  | {
      enabled: true;
      accounts: BillingAccountStatus[];
      rows: ReconciliationRow[];
      totals: ReconciliationTotals;
      coverage: ReconciliationCoverage;
      calibration: CalibrationHint[];
      from_date: string;
      to_date: string;
      group_by: ReconciliationGroupBy;
      truncated: boolean;
    };

export interface BillingAccountSyncResult {
  account: string;
  ok: boolean;
  error?: string;
  skipped?: boolean | number;
  inserted?: number;
  updated?: number;
  unchanged?: number;
  deleted?: number;
}

export type BillingTestResult = { ok: true; rows: number; skipped: number } | { ok: false; error: string };

const BASE = 'huf.ai.billing.api';

export async function getBillingReconciliation(params?: {
  fromDate?: string;
  toDate?: string;
  groupBy?: ReconciliationGroupBy;
}): Promise<BillingReconciliation> {
  try {
    const res = await call.get(`${BASE}.get_billing_reconciliation`, {
      ...(params?.fromDate ? { from_date: params.fromDate } : {}),
      ...(params?.toDate ? { to_date: params.toDate } : {}),
      ...(params?.groupBy ? { group_by: params.groupBy } : {}),
    });
    return res.message as BillingReconciliation;
  } catch (error) {
    handleFrappeError(error, 'Error fetching billed cost comparison');
  }
}

export async function syncBillingNow(account?: string): Promise<BillingAccountSyncResult[]> {
  try {
    const res = await call.post(`${BASE}.sync_billing_now`, account ? { account } : {});
    return (res?.message?.accounts ?? []) as BillingAccountSyncResult[];
  } catch (error) {
    handleFrappeError(error, 'Error syncing billed costs');
  }
}

export async function testBillingAccount(account: string): Promise<BillingTestResult> {
  try {
    const res = await call.post(`${BASE}.test_billing_account`, { account });
    return res.message as BillingTestResult;
  } catch (error) {
    handleFrappeError(error, 'Error testing billing account');
  }
}

export interface BillingAccountDoc extends BillingAccountStatus {
  account_name?: string;
  org_scope?: string | null;
  lookback_days?: number;
}

const ACCOUNT_FIELDS = [
  'name', 'account_name', 'provider', 'billing_api', 'enabled', 'org_scope', 'lookback_days',
  'last_synced_at', 'last_sync_status', 'last_sync_error',
];

/** Billing accounts for one provider. The admin key is never requested back. */
export async function getBillingAccounts(provider: string): Promise<BillingAccountDoc[]> {
  try {
    const rows = await db.getDocList(doctype['AI Billing Account'], {
      fields: ACCOUNT_FIELDS,
      filters: [['provider', '=', provider]],
      limit: 20,
    });
    return rows as BillingAccountDoc[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching billing accounts');
  }
}

export interface BillingAccountInput {
  provider: string;
  billing_api: string;
  enabled: 0 | 1;
  org_scope?: string;
  /** Write-only: omit to keep the saved key. */
  admin_api_key?: string;
}

export async function saveBillingAccount(name: string | null, data: BillingAccountInput): Promise<BillingAccountDoc> {
  try {
    if (name) {
      await db.updateDoc(doctype['AI Billing Account'], name, data);
      return { name } as BillingAccountDoc;
    }
    return (await db.createDoc(doctype['AI Billing Account'], data)) as unknown as BillingAccountDoc;
  } catch (error) {
    handleFrappeError(error, 'Error saving billing account');
  }
}
