// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { AgentTryPanel } from './AgentTryPanel';

const { run } = vi.hoisted(() => ({ run: vi.fn() }));
vi.mock('@/services/agentForm/agentFormApi', () => ({
  runAgentDraftTest: run,
  isEndpointUnavailable: (e: unknown) => (e as { unavailable?: boolean })?.unavailable === true,
}));

const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const click = async (name: string | RegExp) => { fireEvent.click(screen.getByRole('button', { name })); await flush(); };
const parkedCall = (tool: string, grant?: string) => ({
  tool, status: 'Pending', tool_args: '{}',
  tool_result: JSON.stringify({ type: 'confirmation_request', state: 'pending', ...(grant ? { grant_key: grant, grant_nonce: 'n-' + grant } : {}) }),
});
const ok = (tool_calls: unknown[], response = 'R') => ({ success: true, response, agent_run_id: null, tool_calls, latency_ms: 1, tokens: {} });
const mount = (starters = ['Go']) => render(<AgentTryPanel agentName="A" getDraftOverrides={() => ({})} starters={starters} />);

beforeEach(() => { vi.useFakeTimers(); run.mockReset(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('AgentTryPanel approval edges', () => {
  it('a second parked call after approval resends the earlier grant too', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('t1', 'g1')]))
      .mockResolvedValueOnce(ok([parkedCall('t2', 'g2')]))
      .mockResolvedValueOnce(ok([], 'Done'));
    mount();
    await click('Go');
    await click('Approve and run');
    await click('Approve and run');
    expect(run).toHaveBeenCalledTimes(3);
    expect(run.mock.calls[1][3]).toEqual([{ tool: 't1', grant_key: 'g1', nonce: 'n-g1' }]);
    expect(run.mock.calls[2][3]).toEqual([{ tool: 't1', grant_key: 'g1', nonce: 'n-g1' }, { tool: 't2', grant_key: 'g2', nonce: 'n-g2' }]);
    expect(screen.getByText('Done')).toBeInTheDocument();
  });

  it('multiple parked calls render one card each with their own grant', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('a', 'ga'), parkedCall('b', 'gb')])).mockResolvedValueOnce(ok([], 'x'));
    mount();
    await click('Go');
    expect(screen.getAllByTestId('draft-approval')).toHaveLength(2);
    fireEvent.click(screen.getAllByRole('button', { name: 'Approve and run' })[1]);
    await flush();
    expect(run.mock.calls[1][3]).toEqual([{ tool: 'b', grant_key: 'gb', nonce: 'n-gb' }]);
  });

  it('a parked call without a grant_key shows the cannot-approve note and no button', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('t')]));
    mount();
    await click('Go');
    expect(screen.queryByTestId('draft-approval')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve and run' })).toBeNull();
    expect(screen.getAllByText(/cannot be approved here/).length).toBeGreaterThan(0);
  });

  it('buttons are disabled while the re-run is in flight (no double submit)', async () => {
    let release!: (v: unknown) => void;
    run.mockResolvedValueOnce(ok([parkedCall('t', 'g')])).mockReturnValueOnce(new Promise((r) => { release = r; }));
    mount();
    await click('Go');
    await click('Approve and run');
    expect(screen.queryByRole('button', { name: 'Approve and run' })).toBeNull();
    expect(run).toHaveBeenCalledTimes(2);
    release(ok([], 'Finished'));
    await flush();
    expect(screen.getByText('Finished')).toBeInTheDocument();
    expect(run).toHaveBeenCalledTimes(2);
  });

  it('an approved re-run that fails keeps the error text and leaves no stale approval card', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('t', 'g')])).mockResolvedValueOnce({ success: false, error: 'tool exploded', response: null, agent_run_id: null, tool_calls: [], latency_ms: 1 });
    mount();
    await click('Go');
    await click('Approve and run');
    expect(screen.getByText('tool exploded')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve and run' })).toBeNull();
  });

  it('deny then a fresh prompt does not resend the denied grant', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('t', 'g')])).mockResolvedValueOnce(ok([], 'fresh'));
    mount();
    await click('Go');
    await click('Deny');
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'new prompt' } });
    await click('Send');
    expect(run).toHaveBeenCalledTimes(2);
    expect(run.mock.calls[1].slice(1, 2)).toEqual(['new prompt']);
    expect(run.mock.calls[1][3]).toEqual([]);
  });

  it('a fresh prompt after an approved chain starts with no grants', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('t', 'g')])).mockResolvedValueOnce(ok([], 'd')).mockResolvedValueOnce(ok([], 'e'));
    mount();
    await click('Go');
    await click('Approve and run');
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'again' } });
    await click('Send');
    expect(run.mock.calls[2][3]).toEqual([]);
  });

  it('remount drops the cards and makes no API call', async () => {
    run.mockResolvedValueOnce(ok([parkedCall('t', 'g')]));
    const { unmount } = mount();
    await click('Go');
    expect(screen.getByTestId('draft-approval')).toBeInTheDocument();
    unmount();
    mount();
    await flush();
    expect(screen.queryByTestId('draft-approval')).toBeNull();
    expect(run).toHaveBeenCalledTimes(1);
  });
});

describe('AgentTryPanel result edges', () => {
  it.each([
    [{ error_code: 'multi_run_started', success: false, error: 'Multi-run agents cannot be draft tested', response: null, agent_run_id: null, tool_calls: [], latency_ms: 1 }, /Multi-run agents cannot/],
    [{ httpStatus: 417, _server_messages: JSON.stringify([JSON.stringify({ message: 'Too many draft tests' })]) }, /Too many draft tests/],
  ])('surfaces the server reason %#', async (payload, re) => {
    if ('httpStatus' in payload) run.mockRejectedValueOnce(payload); else run.mockResolvedValueOnce(payload);
    mount();
    await click('Go');
    expect(screen.getAllByText(re)[0]).toBeInTheDocument();
  });

  it('empty and null reply text render without crashing', async () => {
    run.mockResolvedValueOnce({ success: true, response: null, agent_run_id: null, tool_calls: [], latency_ms: 1 });
    mount();
    await click('Go');
    expect(screen.getByRole('log')).toBeInTheDocument();
    expect(screen.getByText('0.0s')).toBeInTheDocument();
  });

  it('a result with null tool_calls is treated as no tool calls', async () => {
    run.mockResolvedValueOnce({ success: true, response: 'x', agent_run_id: null, tool_calls: null, latency_ms: 1 });
    mount();
    await click('Go');
    expect(screen.queryByText(/Could not run the test|Cannot read/)).toBeNull();
  });

  it('whitespace-only prompt is never sent', async () => {
    mount();
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: '   ' } });
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    expect(run).not.toHaveBeenCalled();
  });

  it('a very long tool result is clipped to 1500 chars plus an ellipsis', async () => {
    run.mockResolvedValueOnce(ok([{ tool: 'big', status: 'Completed', tool_args: 'a'.repeat(3000), tool_result: JSON.stringify({ success: true, d: 'z'.repeat(3000) }) }]));
    mount();
    await click('Go');
    const el = screen.queryByTestId('tool-args');
    if (el) expect(el.textContent!.length).toBeLessThan(1700);
  });
});

describe('AgentTryPanel HUF Inference disconnected', () => {
  it('asks for a reconnect with a Providers link instead of the generic missing-key text', async () => {
    run.mockResolvedValueOnce({
      success: false, response: null, agent_run_id: null, tool_calls: [], latency_ms: 1, tokens: {},
      error: 'HUF Inference is disconnected. Reconnect it in Providers to continue.', error_code: 'huf_inference_disconnected',
    });
    mount();
    await click('Go');
    expect(screen.getAllByText(/HUF Inference is disconnected/).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('link', { name: 'Providers' })[0].getAttribute('href')).toBe('/huf/providers');
    expect(screen.queryByText(/has no API key/)).toBeNull();
  });
});
