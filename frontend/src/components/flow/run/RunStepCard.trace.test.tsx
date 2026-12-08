// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { RunStepCard } from './RunStepCard';
import type { StoryStep } from '@/lib/flow-run/story/runSteps';

function step(extra: Record<string, unknown> = {}): StoryStep {
  return {
    id: 'n1',
    phrase: 'Send the message',
    title: '',
    status: 'done',
    output: undefined,
    ...extra,
  } as unknown as StoryStep;
}

const props = {
  names: {},
  titleOf: () => null,
  toolIdOf: () => undefined,
  canManage: false,
  onOpenStep: vi.fn(),
};

function renderCard(s: StoryStep) {
  return render(<ol><RunStepCard step={s} {...props} /></ol>);
}

describe('RunStepCard trace attributes (T05-PR12)', () => {
  it('exposes the step span ids when the step carries them', () => {
    renderCard(step({ trace: { trace_id: 't1', span_id: 's1', parent_span_id: 'p1' } }));
    const li = screen.getByTestId('flow-run-step-n1');
    expect(li.getAttribute('data-trace-id')).toBe('t1');
    expect(li.getAttribute('data-span-id')).toBe('s1');
    expect(li.getAttribute('data-parent-span-id')).toBe('p1');
  });

  it('omits the attributes for steps without a recorded span', () => {
    renderCard(step());
    const li = screen.getByTestId('flow-run-step-n1');
    expect(li.hasAttribute('data-trace-id')).toBe(false);
    expect(li.hasAttribute('data-span-id')).toBe(false);
    expect(li.hasAttribute('data-parent-span-id')).toBe(false);
  });
});

describe('RunStepCard decision trace', () => {
  it('shows the decision trace block when the output carries one', () => {
    const out = { decision_trace: { policy: 'route-ticket', outcome: 'answered', answers: [], next_node_id: null, reason: 'clear', latency_ms: 5, error_code: null } };
    renderCard(step({ output: out }));
    expect(screen.getByTestId('flow-run-step-n1').textContent).toContain('route-ticket');
  });
  it('renders no block for plain output', () => {
    renderCard(step({ output: { a: 1 } }));
    expect(screen.getByTestId('flow-run-step-n1').textContent).not.toContain('route-ticket');
  });
});
