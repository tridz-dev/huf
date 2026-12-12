// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { gatewayFixture } from '@/components/whatsapp/overview/fixtures';

vi.mock('@/services/whatsappHealthApi', async (orig) => ({
  ...(await orig<typeof import('@/services/whatsappHealthApi')>()),
  getSetupStatus: vi.fn(),
  checkToken: vi.fn(),
}));
vi.mock('@/services/channels/channelsApi', () => ({ listConversations: vi.fn() }));
vi.mock('@/services/solutionsApi', () => ({ getNumberSummary: vi.fn().mockResolvedValue(null) }));
import { checkToken, getSetupStatus } from '@/services/whatsappHealthApi';
import { listConversations } from '@/services/channels/channelsApi';
import { HomeDashboard } from './HomeDashboard';

function status(name: string, message: string): Awaited<ReturnType<typeof getSetupStatus>> {
  return {
    ok: true,
    data: {
      success: true,
      connector_available: true,
      gateway: gatewayFixture({ name, reasons: [{ code: 'recent_error', severity: 'warning', message }] }),
    },
  };
}

function dashboard(gateway: string) {
  return <MemoryRouter><HomeDashboard gateway={gateway} /></MemoryRouter>;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getSetupStatus).mockResolvedValue({
    ok: true,
    data: { success: true, connector_available: true, gateway: gatewayFixture({ reasons: [{ code: 'recent_error', severity: 'warning', message: 'Boom happened' }] }) },
  } as never);
  vi.mocked(listConversations).mockImplementation(async (_g, o) => ({
    ok: true,
    data: { items: Array(o?.status === 'ai' ? 2 : o?.status === 'handed_off' ? 1 : 5).fill({}), has_more: false },
  }) as never);
});

describe('HomeDashboard', () => {
  it('shows counters, needs-attention, actions and connection placeholders', async () => {
    render(<MemoryRouter><HomeDashboard gateway="GW-1" /></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId('counter-Conversations').textContent).toBe('5'));
    expect(screen.getByTestId('counter-AI-resolved').textContent).toBe('2');
    expect(screen.getByTestId('counter-Handed off').textContent).toBe('1');
    expect(screen.getByTestId('counter-Template sends').textContent).toBe('—');
    expect(await screen.findByText('Boom happened')).toBeTruthy();
    expect(screen.getByText('New broadcast')).toBeTruthy();
    expect(screen.getAllByText('Set up in Connections')).toHaveLength(3);
  });

  it('falls back to a dash when conversations are unavailable', async () => {
    vi.mocked(listConversations).mockResolvedValue({ ok: false, error: 'nope' } as never);
    render(<MemoryRouter><HomeDashboard gateway="GW-1" /></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId('counter-Handed off').textContent).toBe('—'));
  });

  it('keeps the current gateway health when a previous status arrives late', async () => {
    let finishPrevious!: (result: Awaited<ReturnType<typeof getSetupStatus>>) => void;
    vi.mocked(getSetupStatus)
      .mockImplementationOnce(() => new Promise((resolve) => { finishPrevious = resolve; }))
      .mockResolvedValueOnce(status('GW-2', 'Current gateway health'));
    const { rerender } = render(dashboard('GW-1'));
    rerender(dashboard('GW-2'));
    await screen.findByText('Current gateway health');

    await act(async () => finishPrevious(status('GW-1', 'Previous gateway health')));

    expect(screen.getByText('Current gateway health')).toBeInTheDocument();
    expect(screen.queryByText('Previous gateway health')).not.toBeInTheDocument();
  });

  it('ignores a previous gateway token check and allows a check on the current gateway', async () => {
    let finishPrevious!: (result: Awaited<ReturnType<typeof checkToken>>) => void;
    vi.mocked(getSetupStatus)
      .mockResolvedValueOnce(status('GW-1', 'Previous gateway health'))
      .mockResolvedValueOnce(status('GW-2', 'Current gateway health'))
      .mockResolvedValueOnce(status('GW-2', 'Refreshed gateway health'));
    vi.mocked(checkToken)
      .mockImplementationOnce(() => new Promise((resolve) => { finishPrevious = resolve; }))
      .mockResolvedValueOnce({ ok: true, data: { success: true } });
    const { rerender } = render(dashboard('GW-1'));
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }));
    rerender(dashboard('GW-2'));
    await screen.findByText('Current gateway health');
    const check = screen.getByRole('button', { name: 'Check now' });
    expect(check).toBeEnabled();

    await act(async () => finishPrevious({ ok: true, data: { success: true } }));

    expect(getSetupStatus).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Current gateway health')).toBeInTheDocument();
    fireEvent.click(check);
    expect(await screen.findByText('Refreshed gateway health')).toBeInTheDocument();
    expect(checkToken).toHaveBeenLastCalledWith('GW-2');
  });

  it('shows a resolved check failure and keeps the cached health visible', async () => {
    vi.mocked(checkToken).mockResolvedValueOnce({ ok: false, error: 'Check unavailable' });
    render(dashboard('GW-1'));
    const check = await screen.findByRole('button', { name: 'Check now' });
    fireEvent.click(check);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not check gateway health.');
    expect(screen.getByText('Boom happened')).toBeVisible();
    expect(check).toBeEnabled();
    expect(getSetupStatus).toHaveBeenCalledTimes(1);
  });

  it('does not refresh after a pending token check settles on unmount', async () => {
    let finishCheck!: (result: Awaited<ReturnType<typeof checkToken>>) => void;
    vi.mocked(checkToken).mockImplementationOnce(() => new Promise((resolve) => { finishCheck = resolve; }));
    const { unmount } = render(dashboard('GW-1'));
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }));
    unmount();

    await act(async () => finishCheck({ ok: true, data: { success: true } }));

    expect(getSetupStatus).toHaveBeenCalledTimes(1);
  });

  it('ends loading and shows an error if the current setup request rejects', async () => {
    vi.mocked(getSetupStatus).mockRejectedValueOnce(new Error('Request failed'));
    render(dashboard('GW-1'));

    expect(await screen.findByText('Could not load gateway health.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Loading health')).not.toBeInTheDocument();
  });

  it('shows an error and restores the check action if the current token check rejects', async () => {
    vi.mocked(checkToken).mockRejectedValueOnce(new Error('Check failed'));
    render(dashboard('GW-1'));
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }));

    expect(await screen.findByText('Could not check gateway health.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Check now' })).toBeEnabled();
  });
});
