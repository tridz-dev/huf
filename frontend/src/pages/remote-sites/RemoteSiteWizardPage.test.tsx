// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import RemoteSiteWizardPage from './RemoteSiteWizardPage';
import * as api from '@/services/remote-sites/remoteSitesApi';

vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));
vi.mock('@/services/gatewayApi', () => ({ getAvailableAgents: vi.fn().mockResolvedValue([]) }));
vi.mock('@/services/remote-sites/remoteSitesApi', () => ({
  addRemoteSite: vi.fn(),
  bindAgentToCredential: vi.fn(),
  getCodeReportsNotice: vi.fn().mockResolvedValue(''),
  listRemoteSites: vi.fn(),
  probeCredential: vi.fn(),
  saveCredential: vi.fn(),
}));

const site = { name: 'S1', site_name: 'Shop', site_url: 'https://shop.example.com', credentials: [] };
const renderAt = (url: string) => render(<MemoryRouter initialEntries={[url]}><RemoteSiteWizardPage /></MemoryRouter>);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('RemoteSiteWizardPage', () => {
  it('says so when the preset site is not found', async () => {
    vi.mocked(api.listRemoteSites).mockResolvedValue([]);
    renderAt('/connect?site=gone');
    expect((await screen.findByRole('alert')).textContent).toContain('not found');
  });

  it('marks the current step, moves focus to its heading and submits the key form with Enter', async () => {
    vi.mocked(api.listRemoteSites).mockResolvedValue([site] as never);
    vi.mocked(api.saveCredential).mockResolvedValue({ stored: 0, error_code: 'bad_key', friendly_message: 'No.', tier: '' } as never);
    const user = userEvent.setup();
    renderAt('/connect?site=S1');
    const heading = await screen.findByRole('heading', { name: 'Paste the key and secret' });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(screen.getByText('(current)')).toBeTruthy();
    expect((screen.getByLabelText('API secret') as HTMLInputElement).autocomplete).toBe('new-password');
    await user.type(screen.getByLabelText('API key'), 'k1');
    await user.type(screen.getByLabelText('API secret'), 's1{Enter}');
    await waitFor(() => expect(api.saveCredential).toHaveBeenCalled());
    expect((await screen.findAllByRole('alert'))[0].textContent).toContain('No.');
  });
});
