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
