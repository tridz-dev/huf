import { describe, expect, it } from 'vitest';
import { deltaLabel, formatMoney, formatPct, sparkPoints } from './overviewFormat';

describe('overviewFormat', () => {
  it('formats rates and never invents a zero for missing data', () => {
    expect(formatPct(0.068)).toBe('6.8%');
    expect(formatPct(null)).toBe('No data');
  });

  it('describes change vs the prior period', () => {
    expect(deltaLabel(412, 349, 'count')).toEqual({ text: '+18% vs prior', tone: 'neutral' });
    expect(deltaLabel(0.74, 0.71, 'score')).toEqual({ text: '+0.03', tone: 'good' });
    expect(deltaLabel(0.068, 0.049, 'rate-bad')).toEqual({ text: '+1.9 pts', tone: 'bad' });
    expect(deltaLabel(5, 0, 'count')).toBeNull();
    expect(deltaLabel(null, 0.5, 'score')).toBeNull();
  });

  it('formats money', () => {
    expect(formatMoney(10.8567)).toBe('$10.86');
  });

  it('builds sparkline points, skipping null days', () => {
    expect(sparkPoints([0, null, 1], 100, 10)).toBe('0,10 100,0');
    expect(sparkPoints([], 100, 10)).toBe('');
    expect(sparkPoints([0.5, 0.5], 100, 10)).toBe('0,5 100,5');
  });
});
