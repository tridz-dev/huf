// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { act, cleanup, render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../services/flowApi', () => ({ getPendingApprovals: vi.fn(), approveFlowRun: vi.fn(), rejectFlowRun: vi.fn() }));
vi.mock('../contexts/UserContext', () => ({ useUser: () => ({ isAuthenticated: true }) }));
vi.mock('@/lib/serverTime', () => ({ formatAbsoluteTime: () => 'now', parseServerDate: (v: string) => new Date(v), useSiteTimezone: () => 'UTC' }));
vi.mock('@/utils/time', () => ({ formatTimeAgo: () => 'just now' }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { toast } from 'sonner';
import { approveFlowRun, getPendingApprovals, rejectFlowRun } from '../services/flowApi';
import { ApprovalsBell } from './ApprovalsBell';

const item = (id: string) => ({
  flow_run_id: id, flow_id: 'f', flow_name: 'Ship', current_node_id: 'ask', title: 'Approval Required',
  message: 'Ship it?', instructions: 'Ship it?', approval_type: 'role', started_at: null, waiting_since: null, view_link: '',
});
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const items = (n: number) => Array.from({ length: n }, (_, i) => item(`r${i}`));

async function mount() {
  render(<MemoryRouter><ApprovalsBell /></MemoryRouter>);
  await flush();
}
const open = async () => { fireEvent.click(screen.getByTestId('flow-approvals-bell')); await flush(); };

beforeEach(() => { vi.useFakeTimers(); vi.clearAllMocks(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('ApprovalsBell edges', () => {
  it('shows no badge and the empty message when nothing is waiting', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValue([]);
    await mount();
    expect(screen.queryByTestId('flow-approvals-count')).toBeNull();
    await open();
    expect(screen.getByText('No approvals waiting')).toBeInTheDocument();
  });

  it('a null list is treated as empty', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValue(null as never);
    await mount();
    expect(screen.queryByTestId('flow-approvals-count')).toBeNull();
  });

  it.each([[1, '1'], [9, '9'], [10, '9+'], [120, '9+']])('badge for %i waiting reads %s', async (n, text) => {
    vi.mocked(getPendingApprovals).mockResolvedValue(items(n));
    await mount();
    expect(screen.getByTestId('flow-approvals-count')).toHaveTextContent(text);
  });

  it('a failed refetch keeps the previous items', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.mocked(getPendingApprovals).mockResolvedValueOnce(items(2)).mockRejectedValue(new Error('offline'));
    await mount();
    expect(screen.getByTestId('flow-approvals-count')).toHaveTextContent('2');
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    expect(getPendingApprovals).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('flow-approvals-count')).toHaveTextContent('2');
  });

  it.each(['frappe:flow_paused', 'frappe:flow_completed', 'frappe:flow_error'])('realtime event %s triggers a refetch', async (evt) => {
    vi.mocked(getPendingApprovals).mockResolvedValueOnce([]).mockResolvedValue(items(1));
    await mount();
    expect(screen.queryByTestId('flow-approvals-count')).toBeNull();
    await act(async () => { window.dispatchEvent(new Event(evt)); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByTestId('flow-approvals-count')).toHaveTextContent('1');
  });

  it('removes its listeners and timer on unmount', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValue([]);
    const { unmount } = render(<MemoryRouter><ApprovalsBell /></MemoryRouter>);
    await flush();
    unmount();
    const calls = vi.mocked(getPendingApprovals).mock.calls.length;
    window.dispatchEvent(new Event('frappe:flow_paused'));
    await act(async () => { await vi.advanceTimersByTimeAsync(120000); });
    expect(getPendingApprovals).toHaveBeenCalledTimes(calls);
  });

  it('approving a run the server no longer knows shows an error toast and re-reads the list', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValueOnce([item('r1')]).mockResolvedValueOnce([item('r1')]).mockResolvedValue([]);
    vi.mocked(approveFlowRun).mockRejectedValue(new Error('Flow Run r1 is not waiting for approval'));
    await mount();
    await open();
    fireEvent.click(screen.getByTestId('flow-approve-r1'));
    await flush();
    expect(toast.error).toHaveBeenCalledWith('Could not approve', expect.anything());
    expect(toast.success).not.toHaveBeenCalled();
    expect(screen.queryByTestId('flow-approval-r1')).toBeNull();
  });

  it('reject success uses the rejected-path message and the answer moves the run', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValue([item('r1')]);
    vi.mocked(rejectFlowRun).mockResolvedValue({ flow_run_id: 'r1', status: 'Running', current_node_id: 'no' });
    await mount();
    await open();
    fireEvent.click(screen.getByTestId('flow-reject-r1'));
    await flush();
    expect(toast.success).toHaveBeenCalledWith('Rejected. The flow will follow its rejected path.');
  });

  it('reject that fails shows Could not reject', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValue([item('r1')]);
    vi.mocked(rejectFlowRun).mockRejectedValue(new Error('boom'));
    await mount();
    await open();
    fireEvent.click(screen.getByTestId('flow-reject-r1'));
    await flush();
    expect(toast.error).toHaveBeenCalledWith('Could not reject', expect.anything());
  });

  it('buttons re-enable after a failed decision so it can be retried', async () => {
    vi.mocked(getPendingApprovals).mockResolvedValue([item('r1')]);
    vi.mocked(approveFlowRun).mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce({ flow_run_id: 'r1', status: 'Success', current_node_id: 'done' });
    await mount();
    await open();
    fireEvent.click(screen.getByTestId('flow-approve-r1'));
    await flush();
    expect(screen.getByTestId('flow-approve-r1')).not.toBeDisabled();
    fireEvent.click(screen.getByTestId('flow-approve-r1'));
    await flush();
    expect(toast.success).toHaveBeenCalledTimes(1);
  });
});
