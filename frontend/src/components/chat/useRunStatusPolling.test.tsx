// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook } from '@testing-library/react';
import { useState } from 'react';

import { getAgentRunStatus } from '@/services/chatApi';
import type { AgentRunStatusResponse } from '@/services/chatApi';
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

function pendingRun(): MessageType {
  return {
    key: 'AR-1',
    from: 'assistant',
    runStatus: 'Queued',
    versions: [{ id: 'AR-1', content: '' }],
  };
}

function runStatusResponse(status: AgentRunStatusResponse['status']): AgentRunStatusResponse {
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

describe('useRunStatusPolling (grace, overlap, retry)', () => {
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
      .mockResolvedValueOnce(runStatusResponse('Success'));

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
      startedResponse.resolve(runStatusResponse('Started'));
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
