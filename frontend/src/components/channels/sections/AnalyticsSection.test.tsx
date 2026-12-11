// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children, actions }: never) => <div>{actions}{children}</div> }));
const selection = vi.hoisted(() => ({ gateway: 'GW-1' as string | null }));
vi.mock('../useChannelGateway', () => ({ useChannelGateway: () => selection.gateway }));
vi.mock('@/services/channels/analyticsApi', () => ({ getAnalytics: vi.fn(), getRateCard: vi.fn(), saveRateCard: vi.fn() }));
vi.mock('@/components/ui/chart', () => ({
  ChartContainer: ({ children }: never) => <div>{children}</div>,
  ChartTooltip: () => null,
  ChartTooltipContent: () => null,
}));
vi.mock('recharts', () => ({ Bar: () => null, BarChart: () => null, CartesianGrid: () => null, XAxis: () => null, YAxis: () => null }));
import { getAnalytics, getRateCard, saveRateCard, type Analytics } from '@/services/channels/analyticsApi';
import AnalyticsSection from './AnalyticsSection';

const data = (amount: number | null): Analytics => ({
  volume_by_day: [{ date: '2026-10-28', conversations: 3, inbound: 5, outbound: 4 }],
  ai_resolution_rate: 0.75,
  handoff_rate: 0.25,
  median_first_response_seconds: 42,
  broadcast_funnel: { sent: 10, delivered: 8, read: 5, failed: 2 },
  template_quality: [{ name: 'welcome', quality: 'GREEN', category: 'UTILITY' }],
  estimated_spend: { currency: 'USD', amount, is_estimate: true, basis: 'x', missing_rates: amount == null },
});

beforeEach(() => {
  vi.resetAllMocks();
  selection.gateway = 'GW-1';
  vi.mocked(getRateCard).mockResolvedValue({ ok: true, data: { currency: '', rows: [] } });
});

describe('AnalyticsSection', () => {
  it('renders KPIs, quality table and estimate label', async () => {
    vi.mocked(getAnalytics).mockResolvedValue({ ok: true, data: data(null) });
    render(<AnalyticsSection />);
    expect(await screen.findByText('75%')).toBeTruthy();
    expect(screen.getByText('42s')).toBeTruthy();
    expect(screen.getByText('welcome')).toBeTruthy();
    expect(screen.getByText(/Estimate — you pay Meta directly/)).toBeTruthy();
    expect(screen.getByText(/rates are missing/)).toBeTruthy();
  });

  it('changes range and opens rate card editor', async () => {
    vi.mocked(getAnalytics).mockResolvedValue({ ok: true, data: data(12.5) });
    render(<AnalyticsSection />);
    await screen.findByText('USD 12.50');
    await userEvent.click(screen.getByRole('button', { name: '7d' }));
    await waitFor(() => expect(getAnalytics).toHaveBeenCalledTimes(2));
    await userEvent.click(screen.getByRole('button', { name: 'Edit rate card' }));
    expect(await screen.findByLabelText('Rate card editor')).toBeTruthy();
  });
  it('hides previous metrics and ignores an obsolete gateway completion', async () => {
    let finishPrevious!: (value: Awaited<ReturnType<typeof getAnalytics>>) => void;
    vi.mocked(getAnalytics)
      .mockResolvedValueOnce({ ok: true, data: data(12) })
      .mockImplementationOnce(() => new Promise((resolve) => { finishPrevious = resolve; }))
      .mockResolvedValueOnce({ ok: true, data: data(34) });
    const { rerender } = render(<AnalyticsSection />);
    expect(await screen.findByText('USD 12.00')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '7d' }));
    expect(screen.queryByText('USD 12.00')).not.toBeInTheDocument();
    selection.gateway = 'GW-2';
    rerender(<AnalyticsSection />);
    expect(await screen.findByText('USD 34.00')).toBeInTheDocument();

    await act(async () => finishPrevious({ ok: true, data: data(56) }));
    expect(screen.queryByText('USD 56.00')).not.toBeInTheDocument();
    expect(screen.getByText('USD 34.00')).toBeInTheDocument();
  });

  it('ignores a rate card save callback from an earlier range', async () => {
    let finishSave!: (result: Awaited<ReturnType<typeof saveRateCard>>) => void;
    vi.mocked(saveRateCard).mockImplementationOnce(() => new Promise((resolve) => { finishSave = resolve; }));
    vi.mocked(getAnalytics)
      .mockResolvedValueOnce({ ok: true, data: data(12) })
      .mockResolvedValueOnce({ ok: true, data: data(34) })
      .mockResolvedValue({ ok: true, data: data(56) });
    render(<AnalyticsSection />);
    await screen.findByText('USD 12.00');
    fireEvent.click(screen.getByRole('button', { name: 'Edit rate card' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save rate card' }));
    fireEvent.click(screen.getByRole('button', { name: '7d' }));
    await screen.findByText('USD 34.00');

    await act(async () => finishSave({ ok: true, data: { currency: 'USD', rows: [] } }));

    expect(getAnalytics).toHaveBeenCalledTimes(2);
    expect(screen.getByText('USD 34.00')).toBeInTheDocument();
  });

  it('retains current-range metrics when a save triggers a failed refresh', async () => {
    vi.mocked(saveRateCard).mockResolvedValue({ ok: true, data: { currency: 'USD', rows: [] } });
    vi.mocked(getAnalytics)
      .mockResolvedValueOnce({ ok: true, data: data(12) })
      .mockRejectedValueOnce(new Error('Refresh unavailable'))
      .mockResolvedValueOnce({ ok: true, data: data(34) });
    render(<AnalyticsSection />);
    await screen.findByText('USD 12.00');
    fireEvent.click(screen.getByRole('button', { name: 'Edit rate card' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save rate card' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load analytics.');
    expect(screen.getByText('USD 12.00')).toBeInTheDocument();
    expect(getAnalytics).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: 'Save rate card' }));
    expect(await screen.findByText('USD 34.00')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(getAnalytics).toHaveBeenCalledTimes(3);
  });

  it('ignores an older refresh failure for the same selection', async () => {
    let rejectOlder!: (reason: Error) => void;
    vi.mocked(saveRateCard).mockResolvedValue({ ok: true, data: { currency: 'USD', rows: [] } });
    vi.mocked(getAnalytics)
      .mockResolvedValueOnce({ ok: true, data: data(12) })
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectOlder = reject; }))
      .mockResolvedValueOnce({ ok: true, data: data(34) });
    render(<AnalyticsSection />);
    await screen.findByText('USD 12.00');
    fireEvent.click(screen.getByRole('button', { name: 'Edit rate card' }));
    const save = await screen.findByRole('button', { name: 'Save rate card' });
    fireEvent.click(save);
    await waitFor(() => expect(getAnalytics).toHaveBeenCalledTimes(2));
    fireEvent.click(save);
    await screen.findByText('USD 34.00');

    await act(async () => rejectOlder(new Error('Obsolete refresh failure')));
    expect(screen.getByText('USD 34.00')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('clears analytics and ignores pending refresh failures when deselected', async () => {
    let rejectRefresh!: (reason: Error) => void;
    vi.mocked(saveRateCard).mockResolvedValue({ ok: true, data: { currency: 'USD', rows: [] } });
    vi.mocked(getAnalytics)
      .mockResolvedValueOnce({ ok: true, data: data(12) })
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRefresh = reject; }));
    const { rerender } = render(<AnalyticsSection />);
    await screen.findByText('USD 12.00');
    fireEvent.click(screen.getByRole('button', { name: 'Edit rate card' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save rate card' }));
    await waitFor(() => expect(getAnalytics).toHaveBeenCalledTimes(2));

    selection.gateway = null;
    rerender(<AnalyticsSection />);
    expect(screen.queryByText('USD 12.00')).not.toBeInTheDocument();
    await act(async () => rejectRefresh(new Error('Obsolete refresh failure')));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(getAnalytics).toHaveBeenCalledTimes(2);
  });

});
