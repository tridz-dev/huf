// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MODE_LABEL } from './playgroundLogic';
import { applyLabel } from './PlaygroundRail';
import { MultiSelectCombobox } from '@/components/ui/multi-select-combobox';

describe('playground copy', () => {
  it('names modes like the wizard and cards, keeping stored values', () => {
    expect(MODE_LABEL.vector).toBe('Smart');
    expect(MODE_LABEL.hybrid).toBe('Keyword + Smart');
    expect(MODE_LABEL.keyword).toBe('Keyword');
  });
  it('mentions setup A only when comparing', () => {
    expect(applyLabel(false)).toBe('Use these settings for the agent');
    expect(applyLabel(true)).toBe('Use setup A for the agent');
  });
  it('wraps long source chips instead of cutting them', () => {
    render(<MultiSelectCombobox options={[{ value: 'a', label: 'Patient discharge planning guide' }]} values={['a']} onValuesChange={() => {}} wrapLabels />);
    const chip = screen.getByText('Patient discharge planning guide');
    expect(chip.className).not.toContain('truncate');
    expect(chip).toHaveAttribute('title', 'Patient discharge planning guide');
  });
});

describe('playground developer metrics', () => {
  it('keeps the token meter and estimate behind a collapsed details toggle', async () => {
    const { TokenPreview } = await import('./PlaygroundRail');
    const run = { token_preview: { used: 957, budget: 4000, segments: [{ rank: 1, tokens: 957, text: 'hi', included: true }] } } as never;
    const { container } = render(<TokenPreview run={run} />);
    const d = container.querySelector('details') as HTMLDetailsElement;
    expect(d).toBeTruthy();
    expect(d.open).toBe(false);
    expect(d).toHaveTextContent('957 / 4,000');
    expect(d).toHaveTextContent('Estimated at 4 characters per token');
    expect(container.querySelector('[data-testid="token-preview"] > details')).toBe(d);
  });
});
