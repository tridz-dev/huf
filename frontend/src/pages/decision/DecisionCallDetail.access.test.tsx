// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createFrappeError } from '@/lib/frappe-error';
import { getDecisionCall } from '@/services/decision/decisionApi';
import { classifyDecisionCallError } from './decisionCallError';
import DecisionCallDetail from './DecisionCallDetail';

vi.mock('@/services/decision/decisionApi', () => ({ getDecisionCall: vi.fn() }));
vi.mock('@/components/decision/capabilities/useDecisionCapabilities', () => ({
  useDecisionCapabilities: () => ({ canAdmin: false }),
}));
vi.mock('@/components/decision/RuntimeDisabledBanner', () => ({ RuntimeDisabledBanner: () => null }));
vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

function renderPage() {
  render(
    <MemoryRouter initialEntries={['/executions/decisions/call-1']}>
      <Routes>
        <Route path="/executions/decisions/:name" element={<DecisionCallDetail />} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => vi.resetAllMocks());

describe('Decision Call detail load failures', () => {
  it('shows a no-access screen, not the raw controller message, for another user\'s call', async () => {
    vi.mocked(getDecisionCall).mockRejectedValue(
      createFrappeError({ exc_type: 'PermissionError', message: 'Not allowed via controller permission check' })
    );
    renderPage();
    expect(await screen.findByTestId('decision-call-no-access')).toBeTruthy();
    expect(screen.getByText("You don't have access to this decision call")).toBeTruthy();
    expect(screen.queryByText(/controller permission check/)).toBeNull();
  });

  it('shows a not-found screen for a missing call', async () => {
    vi.mocked(getDecisionCall).mockRejectedValue(
      createFrappeError({ exc_type: 'DoesNotExistError', message: 'Decision Call call-1 not found' })
    );
    renderPage();
    expect(await screen.findByTestId('decision-call-not-found')).toBeTruthy();
  });

  it('keeps the generic error alert for other failures', async () => {
    vi.mocked(getDecisionCall).mockRejectedValue(new Error('Database is down'));
    renderPage();
    await waitFor(() => expect(screen.getByText('Database is down')).toBeTruthy());
    expect(screen.queryByTestId('decision-call-no-access')).toBeNull();
  });

  it('classifies by exception type or message', () => {
    expect(classifyDecisionCallError(new Error('Not allowed via controller permission check'))).toBe('no-access');
    expect(classifyDecisionCallError({ exceptionType: 'PermissionError', message: 'x' })).toBe('no-access');
    expect(classifyDecisionCallError(new Error('boom'))).toBe('other');
  });
});
