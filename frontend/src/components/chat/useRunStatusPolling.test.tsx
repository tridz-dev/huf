// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getAgentRunStatus } from '@/services/chatApi';
import type { AgentRunStatusResponse } from '@/services/chatApi';
import type { MessageType } from './types';
import { RUN_STATUS_POLL_GRACE_MS, RUN_STATUS_POLL_INTERVAL_MS, useRunStatusPolling } from './useRunStatusPolling';

vi.mock('@/services/chatApi', () => ({
  getAgentRunStatus: vi.fn(),
}));

function pendingRun(): MessageType {
  return {
    key: 'AR-1',
    from: 'assistant',
    runStatus: 'Queued',
    versions: [{ id: 'AR-1', content: '' }],
  };
}

function status(status: AgentRunStatusResponse['status']): AgentRunStatusResponse {
  return {
    success: true,
    status,
    agent_run_id: 'AR-1',
    conversation_id: 'CONV-1',
    response: status === 'Success' ? 'done' : undefined,
    agent_message_id: status === 'Success' ? 'AM-1' : undefined,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe('useRunStatusPolling', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(getAgentRunStatus).mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('waits for grace, skips overlapping polls, retries a transient failure, and stops at terminal status', async () => {
    const startedResponse = deferred<AgentRunStatusResponse>();
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(getAgentRunStatus)
      .mockReturnValueOnce(startedResponse.promise)
      .mockRejectedValueOnce(new Error('temporary poll failure'))
      .mockResolvedValueOnce(status('Success'));

    const { result } = renderHook(() => {
      const [messages, setMessages] = useState([pendingRun()]);
      useRunStatusPolling(messages, setMessages, 'CONV-1');
      return messages;
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_GRACE_MS - 1);
    });
    expect(getAgentRunStatus).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(getAgentRunStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_INTERVAL_MS * 2);
    });
    expect(getAgentRunStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      startedResponse.resolve(status('Started'));
      await startedResponse.promise;
    });
    expect(result.current[0].runStatus).toBe('Started');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_INTERVAL_MS);
    });
    expect(getAgentRunStatus).toHaveBeenCalledTimes(2);
    expect(consoleError).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_INTERVAL_MS);
    });
    expect(getAgentRunStatus).toHaveBeenCalledTimes(3);
    expect(result.current[0].key).toBe('AM-1');
    expect(result.current[0].runStatus).toBeUndefined();
    expect(result.current[0].versions[0].content).toBe('done');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_INTERVAL_MS * 3);
    });
    expect(getAgentRunStatus).toHaveBeenCalledTimes(3);
  });

  it('clears the grace timer when the hook unmounts', async () => {
    const { unmount } = renderHook(() => {
      const [messages, setMessages] = useState([pendingRun()]);
      useRunStatusPolling(messages, setMessages, 'CONV-1');
    });

    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_STATUS_POLL_GRACE_MS);
    });

    expect(getAgentRunStatus).not.toHaveBeenCalled();
  });
});
