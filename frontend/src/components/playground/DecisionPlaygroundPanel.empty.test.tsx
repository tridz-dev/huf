// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { EMPTY_STATE_MESSAGE } from '@/components/decision/DecisionResultPanel';
import { listDecisionModels, runDecision } from '@/services/decision/decisionApi';
import { DecisionPlaygroundPanel } from './DecisionPlaygroundPanel';

const toast = vi.hoisted(() => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('@/services/decision/decisionApi', () => ({ listDecisionModels: vi.fn(), runDecision: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({
  db: { getDocList: vi.fn().mockResolvedValue([{ name: 'pol-1', policy_name: 'Triage' }]) },
}));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => ({ hasCapability: () => true }) }));

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  toast.error.mockReset();
  vi.mocked(runDecision).mockReset();
  vi.mocked(listDecisionModels).mockResolvedValue([{ name: 'm1', display_name: 'Model 1', enabled: 1 }] as never);
});

it('shows the empty-state message once, inline, and not as a toast', async () => {
  const { rerender } = render(<DecisionPlaygroundPanel runRequest={0} />);
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Policy' })).not.toHaveTextContent('Loading'));
  fireEvent.click(screen.getByRole('combobox', { name: 'Policy' }));
  fireEvent.click(await screen.findByRole('option', { name: 'Triage' }));
  rerender(<DecisionPlaygroundPanel runRequest={1} />);
  await waitFor(() => expect(screen.getAllByText(EMPTY_STATE_MESSAGE)).toHaveLength(1));
  expect(toast.error).not.toHaveBeenCalledWith(EMPTY_STATE_MESSAGE);
  expect(runDecision).not.toHaveBeenCalled();
});
