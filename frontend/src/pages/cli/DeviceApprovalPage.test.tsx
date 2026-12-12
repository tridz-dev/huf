// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DeviceApprovalPage } from './DeviceApprovalPage';

const axios = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({ frappe: { axios } }));

const login = {
  client_name: 'huf-cli',
  requested_scopes: ['agents:read', 'agents:run'],
  expires_at: '2026-12-02 10:10:00',
  default_expires_in_days: 90,
};

function renderPage(path = '/cli-login?user_code=ABCD-EFGH') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <DeviceApprovalPage />
    </MemoryRouter>,
  );
}

describe('DeviceApprovalPage', () => {
  beforeEach(() => {
    axios.get.mockReset();
    axios.post.mockReset();
  });

  it('prefills the code from the query string and shows requested scopes', async () => {
    axios.get.mockResolvedValue({ data: { data: login } });
    renderPage();
    expect(screen.getByLabelText('Code')).toHaveValue('ABCD-EFGH');
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('agents:run')).toBeTruthy();
    expect(axios.get).toHaveBeenCalledWith('/huf/api/v1/auth/device/lookup', {
      params: { user_code: 'ABCD-EFGH' },
    });
  });

  it('approves with the chosen scopes', async () => {
    axios.get.mockResolvedValue({ data: { data: login } });
    axios.post.mockResolvedValue({ data: { data: { status: 'Approved' } } });
    renderPage();
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await userEvent.click(await screen.findByLabelText('agents:run'));
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(screen.getByText('Login approved')).toBeTruthy());
    expect(axios.post).toHaveBeenCalledWith('/huf/api/v1/auth/device/approve', {
      user_code: 'ABCD-EFGH',
      decision: 'approve',
      scopes: ['agents:read'],
      expires_in_days: 90,
    });
  });

  it('denies a login', async () => {
    axios.get.mockResolvedValue({ data: { data: login } });
    axios.post.mockResolvedValue({ data: { data: { status: 'Denied' } } });
    renderPage();
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Deny' }));
    expect(await screen.findByText('Login denied')).toBeTruthy();
  });

  it('shows the server error for an unknown code', async () => {
    axios.get.mockRejectedValue({ response: { data: { error: { message: 'Unknown or expired code.' } } } });
    renderPage();
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Unknown or expired code.');
  });
});
