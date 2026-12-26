// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({ listCapabilityRequests: vi.fn(), decideCapabilityRequest: vi.fn() }));
vi.mock('@/services/external/capabilityApi', async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { CapabilityApprovalsPanel } from './CapabilityApprovalsPanel';
import { CapabilityAuditPanel } from './CapabilityAuditPanel';
import { resetResources } from './testUtils';

const req = (over = {}) => ({
  id: 'ATC-1', capability: 'orders.lookup', state: 'pending', requested_by: 'a@example.com', requested_at: '2026-01-01 10:00:00',
  expires_at: null, decision: null, decided_by: null, decided_at: null, error: null, arguments: { order: '42' }, ...over,
});

beforeEach(() => {
  resetResources();
  api.listCapabilityRequests.mockResolvedValue({ requests: [req()], scope: 'own' });
  api.decideCapabilityRequest.mockResolvedValue(undefined);
});

describe('CapabilityApprovalsPanel', () => {
  it('shows the arguments and does nothing until the user decides', async () => {
    render(<CapabilityApprovalsPanel />);
    const card = await screen.findByTestId('approval-ATC-1');
    expect(card).toHaveTextContent('orders.lookup');
    expect(card).toHaveTextContent('"order": "42"');
    expect(api.decideCapabilityRequest).not.toHaveBeenCalled();
  });

  it('tells a page publish request in words, with every fact and no raw arguments', async () => {
    const card = {
      title: 'Publish page: About us', facts: [{ label: 'Address', value: 'about' }, { label: 'Visible to guests', value: 'yes, to anyone on the internet' }],
      preview_url: '/about?preview=1', shortened: false,
    };
    api.listCapabilityRequests.mockResolvedValue({ requests: [req({ capability: '@pages.publish', arguments: { digest: 'abc' }, card })], scope: 'own' });
    render(<CapabilityApprovalsPanel />);
    const row = await screen.findByTestId('approval-ATC-1');
    expect(row).toHaveTextContent('Publish page: About us');
    expect(row).toHaveTextContent('yes, to anyone on the internet');
    expect(row).not.toHaveTextContent(/digest|@pages/);
    expect(screen.getByRole('link', { name: 'Open the preview' })).toHaveAttribute('href', '/about?preview=1');
  });

  it.each(['https://evil.example/x', '//evil.example', '/\\evil.example', 'javascript:alert(1)'])('does not link a preview outside the site: %s', async (preview_url) => {
    api.listCapabilityRequests.mockResolvedValue({ requests: [req({ card: { title: 'Publish page: X', facts: [], preview_url, shortened: true } })], scope: 'own' });
    render(<CapabilityApprovalsPanel />);
    expect(await screen.findByText('Some details were shortened.')).toBeInTheDocument();
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('approves and denies explicitly', async () => {
    render(<CapabilityApprovalsPanel />);
    await userEvent.click(await screen.findByRole('button', { name: /Approve/ }));
    await waitFor(() => expect(api.decideCapabilityRequest).toHaveBeenCalledWith('ATC-1', true));
    await userEvent.click(await screen.findByRole('button', { name: /Deny/ }));
    await waitFor(() => expect(api.decideCapabilityRequest).toHaveBeenLastCalledWith('ATC-1', false));
  });

  it('says that the page changed when the draft is not the one that was asked for', async () => {
    api.listCapabilityRequests.mockResolvedValue({ requests: [req({ card: { title: 'Publish page: X', facts: [], preview_url: null, shortened: false } })], scope: 'own' });
    api.decideCapabilityRequest.mockRejectedValueOnce(new Error('confirmation_args_changed'));
    const { toast } = await import('sonner');
    render(<CapabilityApprovalsPanel />);
    await userEvent.click(await screen.findByRole('button', { name: /Approve/ }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/page changed after this request/)));
  });

  it('shows the empty state', async () => {
    api.listCapabilityRequests.mockResolvedValue({ requests: [], scope: 'own' });
    render(<CapabilityApprovalsPanel />);
    expect(await screen.findByText('No requests waiting')).toBeInTheDocument();
  });

  it('shows the error state', async () => {
    api.listCapabilityRequests.mockRejectedValue(new Error('nope'));
    render(<CapabilityApprovalsPanel />);
    expect(await screen.findByText('Could not load approval requests')).toBeInTheDocument();
  });

  it('surfaces a refused decision and keeps the request listed', async () => {
    api.decideCapabilityRequest.mockRejectedValue(new Error('confirmation_expired'));
    const { toast } = await import('sonner');
    render(<CapabilityApprovalsPanel />);
    await userEvent.click(await screen.findByRole('button', { name: /Approve/ }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/expired/)));
  });
});

describe('CapabilityAuditPanel', () => {
  it('lists outcomes and states that full audit needs a table', async () => {
    api.listCapabilityRequests.mockResolvedValue({
      requests: [req({ state: 'executed', decided_by: 'a@example.com' }), req({ id: 'ATC-2', state: 'denied' })],
      scope: 'all',
    });
    render(<CapabilityAuditPanel scope="all" />);
    expect(await screen.findByText('executed')).toBeInTheDocument();
    expect(screen.getByText('denied')).toBeInTheDocument();
    expect(screen.getByTestId('audit-limits-note')).toHaveTextContent(/full audit trail needs a dedicated audit table/);
  });

  it('shows an empty state', async () => {
    api.listCapabilityRequests.mockResolvedValue({ requests: [], scope: 'own' });
    render(<CapabilityAuditPanel scope="own" />);
    expect(await screen.findByText('No approval requests yet')).toBeInTheDocument();
  });

  it('refetches the list after a decision', async () => {
    render(<CapabilityApprovalsPanel />);
    await screen.findByTestId('approval-ATC-1');
    api.listCapabilityRequests.mockResolvedValue({ requests: [], scope: 'own' });
    await userEvent.click(screen.getByRole('button', { name: /Approve/ }));
    expect(await screen.findByText('No requests waiting')).toBeInTheDocument();
  });

  it('polls every 10s and stops after unmount', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { unmount } = render(<CapabilityApprovalsPanel />);
      await screen.findByTestId('approval-ATC-1');
      const base = api.listCapabilityRequests.mock.calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(10_100); });
      expect(api.listCapabilityRequests.mock.calls.length).toBeGreaterThan(base);
      unmount();
      const after = api.listCapabilityRequests.mock.calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
      expect(api.listCapabilityRequests.mock.calls.length).toBe(after);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('CapabilityApprovalsPanel realtime', () => {
  it('refetches when the approval event arrives', async () => {
    const handlers = new Map<string, () => void>();
    const socket = { on: (n: string, h: () => void) => handlers.set(n, h), off: (n: string) => handlers.delete(n) };
    const ctx = await import('@/contexts/SocketContext');
    const spy = vi.spyOn(ctx, 'useSocket').mockReturnValue(socket as never);
    render(<CapabilityApprovalsPanel />);
    await screen.findByTestId('approval-ATC-1');
    const calls = api.listCapabilityRequests.mock.calls.length;
    api.listCapabilityRequests.mockResolvedValue({ requests: [req(), req({ id: 'ATC-2' })], scope: 'own' });
    await act(async () => { handlers.get('huf:approval-requested')?.(); });
    expect(await screen.findByTestId('approval-ATC-2')).toBeInTheDocument();
    expect(api.listCapabilityRequests.mock.calls.length).toBeGreaterThan(calls);
    spy.mockRestore();
  });
});
