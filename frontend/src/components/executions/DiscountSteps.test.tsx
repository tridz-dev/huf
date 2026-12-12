// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DiscountSteps, discountSteps } from './DiscountSteps';

const discount = { applied: true, type: 'percent', percent: 20, rule_ref: 'OpenAI/row1', list_cost: 0.5, net_cost: 0.4 };

describe('discount steps', () => {
  it('renders List, Discount, Net', () => {
    render(<DiscountSteps discount={discount} />);
    const text = screen.getByTestId('discount-steps').textContent ?? '';
    expect(text).toContain('List price');
    expect(text).toContain('Discount (20%) · OpenAI');
    expect(text).toContain('Net (stored cost)');
    expect(text).toContain('$0.4000');
  });

  it('adds a batch step when the list cost is half the standard cost', () => {
    const steps = discountSteps({ ...discount, list_cost: 0.5, net_cost: 0.4 }, 0.5, 1);
    expect(steps.map((s) => s.label)).toEqual(['List price', 'After batch (50%)', 'Discount (20%) · OpenAI', 'Net (stored cost)']);
  });

  it('renders nothing without an applied discount', () => {
    expect(discountSteps({ applied: false }, 1)).toEqual([]);
    const { container } = render(<DiscountSteps discount={{ applied: false }} />);
    expect(container.firstChild).toBeNull();
  });
});
