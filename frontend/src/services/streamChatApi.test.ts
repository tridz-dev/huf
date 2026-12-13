// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('./chatApi', () => ({ newConversation: vi.fn(), sendMessageToConversation: vi.fn(), getAgentRunStatus: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: { getDocList: vi.fn() } }));
vi.mock('@/components/chat/composer/gatewayRecovery', async (orig) => ({
  ...(await orig<typeof import('@/components/chat/composer/gatewayRecovery')>()),
  recoverRunAfterGateway: vi.fn(),
}));

import { newConversation } from './chatApi';
import { createdConversationIdOf, refreshStreamingAvailability, sendMessage, setStreamingAvailable, streamingAvailable } from './streamChatApi';
import { recoverRunAfterGateway } from '@/components/chat/composer/gatewayRecovery';
import { getStreamRunId } from '@/components/chat/composer/activeRun';

const recover = vi.mocked(recoverRunAfterGateway);

function stubFetch(res: Partial<Response>) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res));
}

function sseResponse(frames: unknown[]): Partial<Response> {
  const enc = new TextEncoder();
  const body = new ReadableStream({
    start(c) {
      for (const f of frames) c.enqueue(enc.encode(`data: ${JSON.stringify(f)}\n\n`));
      c.close();
    },
  });
  return { ok: true, status: 200, body } as Partial<Response>;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('sendMessage gateway recovery', () => {
  it.each([502, 503, 504])('polls the run instead of failing at once on %i', async (status) => {
    stubFetch({ ok: false, status });
    recover.mockResolvedValue({
      success: true, queued: false, status: 'Success', response: 'late answer',
      conversation_id: 'C', agent_run_id: 'R', agent_message_id: 'M',
    });
    const res = await sendMessage({ agent: 'a', message: 'hi', conversationId: 'C' }, { useStreaming: true });
    expect(recover).toHaveBeenCalledWith(expect.objectContaining({ conversationId: 'C', runId: null }));
    expect(res.message).toMatchObject({ success: true, response: 'late answer', agent_run_id: 'R' });
    expect(fetch).toHaveBeenCalledTimes(1); // no automatic re-send
  });

  it('reports a failed run with its real error', async () => {
    stubFetch({ ok: false, status: 504 });
    recover.mockResolvedValue({ success: false, queued: false, status: 'Failed', error: 'tool crashed', agent_run_id: 'R' });
    const res = await sendMessage({ agent: 'a', message: 'hi', conversationId: 'C' }, { useStreaming: true });
    expect(res.message).toMatchObject({ success: false, error: 'tool crashed' });
  });

  it('returns a queued ack when the run is still open at the deadline', async () => {
    stubFetch({ ok: false, status: 504 });
    recover.mockResolvedValue({ success: true, queued: true, status: 'Started', conversation_id: 'C', agent_run_id: 'R' });
    const res = await sendMessage({ agent: 'a', message: 'hi', conversationId: 'C' }, { useStreaming: true });
    expect(res.message).toMatchObject({ queued: true, agent_run_id: 'R' });
  });

  it('does not recover from other statuses', async () => {
    stubFetch({ ok: false, status: 500 });
    await expect(
      sendMessage({ agent: 'a', message: 'hi', conversationId: 'C' }, { useStreaming: true })
    ).rejects.toThrow('Request failed: 500');
    expect(recover).not.toHaveBeenCalled();
  });
});

describe('run_started frame', () => {
  it('records the run id while streaming and clears it afterwards', async () => {
    let seen: string | null = null;
    stubFetch(
      sseResponse([
        { type: 'run_started', agent_run_id: 'R9', conversation_id: 'C' },
        { type: 'delta', full_response: 'x' },
        { type: 'complete', success: true, response: 'x', conversation_id: 'C', agent_run_id: 'R9' },
      ])
    );
    await sendMessage(
      { agent: 'a', message: 'hi', conversationId: 'C' },
      { useStreaming: true, onDelta: () => { seen = getStreamRunId(); } }
    );
    expect(seen).toBe('R9');
    expect(getStreamRunId()).toBeNull();
  });
});

describe('sendMessage on a new chat', () => {
  it('sends a client key and recovers the run by it when no conversation id is known', async () => {
    stubFetch({ ok: false, status: 504 });
    recover.mockResolvedValue({
      success: true, queued: false, status: 'Success', response: 'late answer', conversation_id: 'NEW', agent_run_id: 'R',
    });
    const res = await sendMessage({ agent: 'a', message: 'hi' }, { useStreaming: true });
    const sent = JSON.parse(vi.mocked(fetch).mock.calls[0][1]?.body as string);
    expect(sent.client_idempotency_key).toMatch(/^chat-/);
    expect(recover).toHaveBeenCalledWith(expect.objectContaining({ clientKey: sent.client_idempotency_key }));
    expect(res.message).toMatchObject({ conversation_id: 'NEW', run: { response: 'late answer', agent_run_id: 'R' } });
  });
});

describe('B-06 stop the first streamed message of a new chat', () => {
  it('keeps the conversation announced by run_started when the stream is aborted', async () => {
    const controller = new AbortController();
    const enc = new TextEncoder();
    const body = new ReadableStream({
      start(c) {
        c.enqueue(enc.encode(`data: ${JSON.stringify({ type: 'run_started', agent_run_id: 'RUN-1', conversation_id: 'CONV-1' })}\n\n`));
        controller.signal.addEventListener('abort', () => c.error(new DOMException('aborted', 'AbortError')));
      },
    });
    stubFetch({ ok: true, status: 200, body } as Partial<Response>);
    setTimeout(() => controller.abort(), 10);
    const res = await sendMessage({ agent: 'a', message: 'hi' }, { useStreaming: true, signal: controller.signal });
    expect(res.message).toMatchObject({ conversation_id: 'CONV-1', success: true });
    expect((res.message as { run?: { agent_run_id?: string } }).run?.agent_run_id).toBe('RUN-1');
  });
});

describe('B-07 streaming availability', () => {
  it('a failed send does not disable streaming; only a failed ping does', async () => {
    setStreamingAvailable(true);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true }) }));
    await refreshStreamingAvailability();
    expect(streamingAvailable).toBe(true);

    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('down')));
    await refreshStreamingAvailability();
    expect(streamingAvailable).toBe(false);
  });
});

describe('tools off on a new chat', () => {
  it('creates over SSE with tools_enabled=0 in the body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(sseResponse([{ type: 'run_started', agent_run_id: 'R', conversation_id: 'C' }, { type: 'complete', success: true, response: 'ok', conversation_id: 'C' }]));
    vi.stubGlobal('fetch', fetchMock);
    await sendMessage({ agent: 'a', message: 'hi', toolsEnabled: false }, { useStreaming: true });
    expect(newConversation).not.toHaveBeenCalled();
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toMatchObject({ create_new: true, tools_enabled: 0 });
  });

  it('omits the flag when tools are on or the conversation already exists', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => sseResponse([{ type: 'complete', success: true, response: 'ok', conversation_id: 'C' }]));
    vi.stubGlobal('fetch', fetchMock);
    await sendMessage({ agent: 'a', message: 'hi', toolsEnabled: true }, { useStreaming: true });
    await sendMessage({ agent: 'a', message: 'hi', conversationId: 'C', toolsEnabled: false }, { useStreaming: true });
    for (const c of fetchMock.mock.calls) expect(JSON.parse(c[1].body)).not.toHaveProperty('tools_enabled');
  });

  it('REST fallback still creates with tools_enabled=false', async () => {
    vi.mocked(newConversation).mockResolvedValue({ message: { conversation_id: 'C', success: true } } as never);
    await sendMessage({ agent: 'a', message: 'hi', toolsEnabled: false }, { useStreaming: false });
    expect(vi.mocked(newConversation).mock.calls[0][0]).toMatchObject({ tools_enabled: false });
  });
});

describe('T-319 failed first send adopts the server conversation', () => {
  it('carries the run_started conversation id on the thrown error', async () => {
    stubFetch(sseResponse([
      { type: 'run_started', agent_run_id: 'R1', conversation_id: 'CONV-9' },
      { type: 'error', error: 'invalid api key' },
    ]));
    const err = await sendMessage({ agent: 'a', message: 'hi' }, { useStreaming: true }).catch((e) => e);
    expect(err).toBeInstanceOf(Error);
    expect(createdConversationIdOf(err)).toBe('CONV-9');
  });
  it('takes the id from the error payload too, and not for an existing chat', async () => {
    stubFetch(sseResponse([{ type: 'error', error: 'boom', conversation_id: 'CONV-7' }]));
    expect(createdConversationIdOf(await sendMessage({ agent: 'a', message: 'hi' }, { useStreaming: true }).catch((e) => e))).toBe('CONV-7');
    stubFetch(sseResponse([{ type: 'error', error: 'boom', conversation_id: 'CONV-7' }]));
    expect(createdConversationIdOf(await sendMessage({ agent: 'a', message: 'hi', conversationId: 'CONV-7' }, { useStreaming: true }).catch((e) => e))).toBeUndefined();
  });
});

describe('sendMessage decision.trace', () => {
  it('hands the trace payload to onDecisionTrace', async () => {
    const trace = { policy: 'p', outcome: 'answered' };
    stubFetch(sseResponse([
      { type: 'run_started', agent_run_id: 'R', conversation_id: 'C' },
      { type: 'decision.trace', decision_trace: trace },
      { type: 'complete', success: true, response: 'ok', agent_run_id: 'R', conversation_id: 'C' },
    ]));
    const onDecisionTrace = vi.fn();
    await sendMessage({ agent: 'a', message: 'hi', conversationId: 'C' }, { useStreaming: true, onDecisionTrace });
    expect(onDecisionTrace).toHaveBeenCalledWith(trace);
  });
});
