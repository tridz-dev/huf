import { describe, it, expect } from 'vitest';
import {
  WALLET_COPY, gstNote, fmt, creditFor, feeFor, totalFor, feeBreakdown, formatUsd, RECHARGE_PRESETS,
  DEFAULT_RECHARGE_USD, minRechargeUsd, MODEL_HINTS, agentUsageRows, paymentNote, type RechargeTerms,
} from '../walletCopy';

// Terms as the gateway serves them; the app keeps no copy of these values.
const terms: RechargeTerms = { fee_bps: 500, fee_fixed_micros: 300_000, min_recharge_micros: 5_000_000, gst_bps: 1800, fx_inr_per_usd_micros: 85_590_000 };

describe('walletCopy', () => {
  it('the customer receives the full credit and the fee is added on top', () => {
    expect(creditFor(10)).toBe(10);
    expect([5, 10, 25, 50].map((n) => feeFor(n, terms))).toEqual([0.55, 0.8, 1.55, 2.8]);
    expect([5, 10, 25, 50].map((n) => totalFor(n, terms))).toEqual([5.55, 10.8, 26.55, 52.8]);
    expect(feeBreakdown(10, terms)).toBe('Credit $10.00 + processing fee $0.80 = $10.80');
    expect(feeBreakdown(10, terms)).not.toMatch(/\$9/);
  });
  it('follows the terms it is given, not built-in values', () => {
    const other: RechargeTerms = { fee_bps: 1000, fee_fixed_micros: 0, min_recharge_micros: 1, gst_bps: 500 };
    expect(feeFor(10, other)).toBe(1);
    expect(feeBreakdown(10, other)).toBe('Credit $10.00 + processing fee $1.00 = $11.00');
    expect(gstNote(10, other)).toContain('+ 5% GST');
  });
  it('hides the breakdown and prices nothing when the terms are unavailable', () => {
    expect(feeBreakdown(10, null)).toBeNull();
    expect(gstNote(10, null)).toBeNull();
    expect(paymentNote(10, null)).toBe(WALLET_COPY.code_payment_note_plain);
    expect(paymentNote(10, null)).not.toMatch(/\$|\u20b9|GST/);
  });
  it('formatUsd', () => {
    expect(formatUsd(9)).toBe('$9.00');
    expect(formatUsd(22.5)).toBe('$22.50');
  });
  it('fmt fills templates and keeps unknown vars', () => {
    expect(fmt('landing_hint', { recommended: '$10', min: '$5' })).toBe(
      '$10 recommended · add credit from $5 · pay only for what you use',
    );
    expect(fmt('step_of', { n: 1, total: 2 })).toBe('Step 1 of 2');
    expect(fmt('toast_topup')).toBe('Added {credit} credit');
  });
  it('drops the INR hint when the gateway sends no rate', () => {
    const noFx: RechargeTerms = { ...terms, fx_inr_per_usd_micros: undefined };
    expect(gstNote(10, noFx)).toBe('$10.80 + 18% GST');
    expect(paymentNote(10, noFx)).not.toMatch(/INR|\u20b9/);
  });
  it('INR hint follows the rate it is given', () => {
    expect(gstNote(10, { ...terms, fx_inr_per_usd_micros: 100_000_000 })).toContain('\u20b91,274');
  });
  it('constants and keys', () => {
    expect(gstNote(10, terms)).toBe('$10.80 + 18% GST, charged as about \u20b91,091 in INR');
    expect(WALLET_COPY.landing_title).toBe('One wallet.\nEvery leading model.');
    expect(WALLET_COPY.feature_models_title).toBe('One wallet, many models');
    expect(RECHARGE_PRESETS).toEqual([5, 10, 25]);
    expect(minRechargeUsd(terms)).toBe(5);
    expect(minRechargeUsd(null)).toBe(0);
    expect(DEFAULT_RECHARGE_USD).toBe(10);
    expect(MODEL_HINTS['deepseek-v4']).toBe('Low cost');
  });
});

describe('agentUsageRows', () => {
  const r = (key: string, charge_usd_micros: number) => ({ key, charge_usd_micros });
  it('merges unnamed rows under a label and drops zero-cost ones', () => {
    expect(agentUsageRows([r('A', 5), r('', 2), r('  ', 3)])).toEqual([r('A', 5), r(WALLET_COPY.usage_other_agent, 5)]);
    expect(agentUsageRows([r('A', 5), r('', 0)])).toEqual([r('A', 5)]);
  });
});
