// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { listDecisionModels, runDecision } from '@/services/decision/decisionApi';
import { DecisionCompareView } from './DecisionCompareView';

vi.mock('@/services/decision/decisionApi', () => ({ listDecisionModels: vi.fn(), runDecision: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({
  db: { getDocList: vi.fn().mockResolvedValue([{ name: 'pol-1', policy_name: 'Triage' }]) },
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));

beforeEach(() => {
  vi.mocked(listDecisionModels).mockResolvedValue([
    { name: 'm1', display_name: 'Model 1', enabled: 1 },
    { name: 'm2', display_name: 'Model 2', enabled: 1 },
  ] as never);
  vi.mocked(runDecision).mockReset();
});

it('sends the selected policy and model to both runs and shows a per-column error', async () => {
  vi.mocked(runDecision)
    .mockResolvedValueOnce({ status: 'success', response: null } as never)
    .mockRejectedValueOnce(new Error('boom'));
  render(<DecisionCompareView running={false} />);
  fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Models' }), { button: 0 });
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Policy' })).toHaveTextContent('Triage'));
  fireEvent.change(screen.getByPlaceholderText('{"request": "..."}'), { target: { value: '{"request":"hi"}' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  await waitFor(() => expect(runDecision).toHaveBeenCalledTimes(2));
  const [a, b] = vi.mocked(runDecision).mock.calls.map((c) => c[0]);
  expect(a).toMatchObject({ policy: 'pol-1', decision_model: 'm1' });
  expect(b).toMatchObject({ policy: 'pol-1', decision_model: 'm2' });
  expect(await screen.findByText(/boom/)).toBeVisible();
  expect(screen.getByText('success')).toBeVisible();
});

it('does not run on an empty state and shows no false limit warning for an undeclared limit', async () => {
  vi.mocked(listDecisionModels).mockResolvedValue([
    { name: 'm1', display_name: 'Model 1', enabled: 1, state_limit: 0 },
  ] as never);
  render(<DecisionCompareView running={false} />);
  fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Models' }), { button: 0 });
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Policy' })).toHaveTextContent('Triage'));
  fireEvent.change(screen.getByPlaceholderText('{"request": "..."}'), { target: { value: '{"request":"a long enough state"}' } });
  expect(screen.queryByText(/exceeds model limit/i)).toBeNull();
  fireEvent.change(screen.getByPlaceholderText('{"request": "..."}'), { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  expect(runDecision).not.toHaveBeenCalled();
  expect(screen.getByRole('alert')).toHaveTextContent('Add a state first');
});

it('never defaults to a disabled model', async () => {
  vi.mocked(listDecisionModels).mockResolvedValue([
    { name: 'off', display_name: 'Off Model', enabled: 0 },
    { name: 'on1', display_name: 'On One', enabled: 1 },
    { name: 'on2', display_name: 'On Two', enabled: 1 },
  ] as never);
  render(<DecisionCompareView running={false} />);
  fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Models' }), { button: 0 });
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Model 1' })).toHaveTextContent('On One'));
  expect(screen.getByRole('combobox', { name: 'Model 2' })).toHaveTextContent('On Two');
});

it('shows both answers and a metrics table for two different deployments', async () => {
  const ok = (deployment: string, latency: number) => ({
    status: 'success',
    response: {
      answers: { urgent: { question_id: 'urgent', kind: 'judge', value: 0.5, confidence: 1 } },
      deployment_fallback_chain: [deployment],
      latency_ms: latency,
      usage: { input_tokens: 10, output_tokens: 2, cost: 0 },
    },
  });
  vi.mocked(runDecision).mockResolvedValueOnce(ok('dep-a', 12.34) as never).mockResolvedValueOnce(ok('dep-b', 20.5) as never);
  render(<DecisionCompareView running={false} />);
  fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Models' }), { button: 0 });
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Policy' })).toHaveTextContent('Triage'));
  fireEvent.change(screen.getByPlaceholderText('{"request": "..."}'), { target: { value: '{"request":"hi"}' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  expect(await screen.findByText('Metrics Comparison')).toBeVisible();
  expect(screen.getAllByText('Undecided (50% likely yes, 100% confident)')).toHaveLength(2);
  expect(screen.getAllByText('dep-a').length).toBeGreaterThan(0);
  expect(screen.getAllByText('dep-b').length).toBeGreaterThan(0);
  expect(screen.getAllByText('12').length).toBeGreaterThan(0);
});
