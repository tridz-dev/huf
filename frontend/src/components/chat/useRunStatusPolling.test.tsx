// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook } from '@testing-library/react';
import { useState } from 'react';

import { getAgentRunStatus } from '@/services/chatApi';
import {
  RUN_STATUS_POLL_GRACE_MS,
  RUN_STATUS_POLL_INTERVAL_MS,
  useRunStatusPolling,
} from './useRunStatusPolling';
import type { MessageType } from './types';

vi.mock('@/services/chatApi', () => ({ getAgentRunStatus: vi.fn() }));

const pending: MessageType = {
  key: 'AR-1',
  from: 'assistant',
  runStatus: 'Started',
  agentRunId: 'AR-1',
  versions: [{ id: 'AR-1', content: '' }],
};

function setup() {
  return renderHook(() => {
    const [messages, setMessages] = useState<MessageType[]>([pending]);
    useRunStatusPolling(messages, setMessages, 'CONV-1');
    return messages;
  });
}

describe('useRunStatusPolling (B-09)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(getAgentRunStatus).mockReset();
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('keeps a long-running run pending past 10 minutes instead of marking it Failed', async () => {
    vi.mocked(getAgentRunStatus).mockResolvedValue({
      success: true,
      queued: false,
      status: 'Started',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
    });
    const { result } = setup();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(11 * 60 * 1000);
    });

    expect(result.current[0].runStatus).toBe('Started');
    expect(result.current[0].error).toBeUndefined();
    expect(getAgentRunStatus).toHaveBeenCalled();
  });

  it('applies the real outcome when the server finally reports it', async () => {
    vi.mocked(getAgentRunStatus).mockResolvedValue({
      success: true,
      queued: false,
      status: 'Success',
      response: 'done',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
    });
    const { result } = setup();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_GRACE_MS + RUN_STATUS_POLL_INTERVAL_MS);
    });

    expect(result.current[0].runStatus).toBe('Success');
    expect(result.current[0].versions[0].content).toBe('done');
  });
});

describe('still-running hint (B-09 follow-up)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(getAgentRunStatus).mockReset();
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('flags a run as stalled after 10 minutes without changing its status', async () => {
    vi.mocked(getAgentRunStatus).mockResolvedValue({
      success: true, queued: false, status: 'Started', agent_run_id: 'AR-1', conversation_id: 'CONV-1',
    });
    const { result } = renderHook(() => {
      const [messages, setMessages] = useState<MessageType[]>([pending]);
      const polling = useRunStatusPolling(messages, setMessages, 'CONV-1');
      return { messages, polling };
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(9 * 60 * 1000); });
    expect(result.current.polling.stalledRuns.has('AR-1')).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(61 * 1000); });
    expect(result.current.polling.stalledRuns.has('AR-1')).toBe(true);
    expect(result.current.messages[0].runStatus).toBe('Started');
    expect(result.current.messages[0].error).toBeUndefined();

    vi.mocked(getAgentRunStatus).mockClear();
    await act(async () => { await result.current.polling.checkStatus('AR-1'); });
    expect(getAgentRunStatus).toHaveBeenCalledWith('AR-1');
    expect(result.current.polling.stalledRuns.has('AR-1')).toBe(false);
  });
});
