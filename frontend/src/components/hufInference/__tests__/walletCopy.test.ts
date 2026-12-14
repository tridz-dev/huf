import { describe, it, expect } from 'vitest';
import {
  WALLET_COPY, gstNote, fmt, creditFor, formatUsd, RECHARGE_PRESETS, MIN_RECHARGE_USD,
  DEFAULT_RECHARGE_USD, MODEL_HINTS, agentUsageRows,
} from '../walletCopy';

describe('walletCopy', () => {
  it('creditFor applies the fee', () => {
    expect(creditFor(10)).toBe(9);
    expect(creditFor(25)).toBe(22.5);
    expect(creditFor(5)).toBe(4.5);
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
  it('constants and keys', () => {
    expect(gstNote(10)).toBe('$10 + 18% GST, charged as about \u20b91,010 in INR');
    expect(WALLET_COPY.landing_title).toBe('One wallet.\nEvery leading model.');
    expect(WALLET_COPY.feature_models_title).toBe('One wallet, many models');
    expect(RECHARGE_PRESETS).toEqual([5, 10, 25]);
    expect(MIN_RECHARGE_USD).toBe(5);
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
