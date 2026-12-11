// @vitest-environment jsdom
import { act, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { getChildRuns, type AgentRunStep } from '@/services/agentRunApi';
import { TraceRail } from './TraceRail';

vi.mock('@/services/agentRunApi', () => ({ getChildRuns: vi.fn() }));

it('clears the spinner when the selected run is removed during loading', async () => {
  let resolveRuns!: (steps: AgentRunStep[]) => void;
  vi.mocked(getChildRuns).mockReturnValueOnce(new Promise((resolve) => { resolveRuns = resolve; }));
  const { container, rerender } = render(<TraceRail agentRunId="run-1" />);
  expect(screen.getByText('Loading trace…')).toBeVisible();
  expect(container.querySelector('.animate-spin')).toBeInTheDocument();

  rerender(<TraceRail />);
  expect(screen.getByText('Run a prompt to see its trace here.')).toBeVisible();
  expect(container.querySelector('.animate-spin')).not.toBeInTheDocument();

  await act(async () => resolveRuns([{ name: 'late-step' }]));
  expect(screen.getByText('Run a prompt to see its trace here.')).toBeVisible();
  expect(screen.queryByText('late-step')).not.toBeInTheDocument();
  expect(container.querySelector('.animate-spin')).not.toBeInTheDocument();
});
