// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { aggregateSourceNote, costSourceNote } from '@/lib/cost/costSourceNote';
import { CostSourceNote } from './CostSourceNote';

describe('costSourceNote copy', () => {
  it('estimated from a synced list', () => {
    const n = costSourceNote({ source: 'genai_prices', priceList: 'genai-prices', priceListSyncedAt: '2026-12-10T03:00:00Z', hasSnapshot: true });
    expect(n.kind).toBe('estimated');
    expect(n.text).toBe('Estimated from genai-prices (synced 2026-12-10). Not billed by the provider; may be inaccurate.');
  });

  it('custom price', () => {
    const n = costSourceNote({ source: 'custom', pricedAt: '2026-12-11T10:00:00+00:00', hasSnapshot: true });
    expect(n.text).toBe('Estimated from your custom price (updated 2026-12-11). Not billed by the provider.');
  });

  it('provider reported', () => {
    const n = costSourceNote({ source: 'provider_reported', provider: 'OpenRouter', hasSnapshot: true });
    expect(n.text).toBe('Billed amount reported by OpenRouter.');
  });

  it('mixed', () => {
    expect(costSourceNote({ source: 'mixed', hasSnapshot: true }).text).toBe(
      'Estimated from multiple price lists. Not billed by the provider; may be inaccurate.',
    );
  });

  it('older runs without a snapshot', () => {
    expect(costSourceNote({ source: 'provider_reported', hasSnapshot: false }).text).toBe(
      'Estimated. Price source not recorded for older runs.',
    );
    expect(costSourceNote({}).kind).toBe('missing');
  });

  it('adds the discount sentence', () => {
    const n = costSourceNote({
      source: 'litellm',
      pricingVersion: 'litellm==1.83.0',
      discount: { applied: true, percent: 20, rule_ref: 'OpenAI/abc123' },
      hasSnapshot: true,
    });
    expect(n.discountText).toBe('Includes OpenAI discount (20%).');
  });

  it('aggregates by kind', () => {
    expect(aggregateSourceNote(['custom', 'custom']).kind).toBe('custom');
    expect(aggregateSourceNote(['provider_reported']).kind).toBe('provider_reported');
    expect(aggregateSourceNote({ genai_prices: 3, litellm: 1 }).kind).toBe('mixed');
    expect(aggregateSourceNote(undefined).text).toContain('Estimated');
  });
});

describe('CostSourceNote component', () => {
  const note = costSourceNote({ source: 'mixed', hasSnapshot: true, discount: { applied: true, percent: 10, rule_ref: 'Acme/x' } });

  it('inline shows the text and the discount', () => {
    render(<CostSourceNote note={note} />);
    const el = screen.getByTestId('cost-source-note');
    expect(el.textContent).toContain('Estimated from multiple price lists');
    expect(el.textContent).toContain('Includes Acme discount (10%).');
  });

  it('badge shows the short label', () => {
    render(<CostSourceNote note={note} variant="badge" />);
    expect(screen.getByTestId('cost-source-note').textContent).toBe('Mixed');
  });

  it('tooltip is labelled with the full note', () => {
    render(<CostSourceNote note={note} variant="tooltip" />);
    expect(screen.getByTestId('cost-source-note').getAttribute('aria-label')).toContain('Not billed by the provider');
  });
});
