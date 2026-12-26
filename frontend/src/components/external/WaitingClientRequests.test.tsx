// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const api = vi.hoisted(() => ({ listCapabilityRequests: vi.fn() }));
vi.mock('@/services/external/capabilityApi', async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock('@/services/flowApi', () => ({ getPendingApprovals: vi.fn(async () => []), approveFlowRun: vi.fn(), rejectFlowRun: vi.fn() }));
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ isAuthenticated: true, user: { name: 'a@example.com' } }) }));

import { ApprovalsBell } from '../ApprovalsBell';
import { CLIENT_APPROVALS_PATH } from './useWaitingClientRequests';
import { resetResources } from './testUtils';

const req = (id: string, over = {}) => ({
  id, capability: '@pages.publish', state: 'pending', requested_by: 'a@example.com', requested_at: null, arguments: {},
  card: { title: 'Publish page: About us', facts: [], preview_url: null, shortened: false }, ...over,
});

beforeEach(() => {
  resetResources();
});

describe('client requests in the approvals bell', () => {
  it('counts and lists the requests of this person, with a link to the page that decides them', async () => {
    api.listCapabilityRequests.mockResolvedValue({ requests: [req('1'), req('2', { requested_by: 'b@example.com' })], scope: 'all' });
    render(<MemoryRouter><ApprovalsBell /></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId('flow-approvals-count')).toHaveTextContent('1'));
    await userEvent.click(screen.getByTestId('flow-approvals-bell'));
    expect(await screen.findByTestId('client-request-1')).toHaveTextContent('Publish page: About us');
    expect(screen.queryByTestId('client-request-2')).toBeNull();
    expect(screen.queryByText('No approvals waiting')).toBeNull();
    const review = screen.getByRole('link', { name: 'Review' });
    expect(review).toHaveAttribute('href', CLIENT_APPROVALS_PATH);
    await userEvent.click(review);
    await waitFor(() => expect(screen.queryByTestId('flow-approvals-panel')).toBeNull());
  });

  it('says nothing waits when the list cannot be read', async () => {
    api.listCapabilityRequests.mockRejectedValue(new Error('down'));
    render(<MemoryRouter><ApprovalsBell /></MemoryRouter>);
    await userEvent.click(screen.getByTestId('flow-approvals-bell'));
    expect(await screen.findByText('No approvals waiting')).toBeInTheDocument();
  });
});
