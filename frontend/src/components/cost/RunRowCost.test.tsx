// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RunRowCost } from './RunRowCost';

const tip = () => screen.getByTestId('cost-source-note').getAttribute('aria-label');

describe('RunRowCost tooltip', () => {
  it('does not call an older run billed when it has no pricing snapshot', () => {
    render(<RunRowCost run={{ cost: 0.5, cost_source: 'provider_reported' }} />);
    expect(tip()).toBe('Estimated. Price source not recorded for older runs.');
  });

  it('says estimated-from-older for any source without a snapshot', () => {
    render(<RunRowCost run={{ cost: 0.5, cost_source: 'litellm' }} />);
    expect(tip()).toBe('Estimated. Price source not recorded for older runs.');
  });

  it('says billed only when the snapshot is present', () => {
    render(<RunRowCost run={{ cost: 0.5, cost_source: 'provider_reported', has_pricing_snapshot: 1 }} />);
    expect(tip()).toBe('Billed amount reported by the provider.');
  });
});
