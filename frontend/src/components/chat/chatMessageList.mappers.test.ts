import { describe, it, expect } from 'vitest';
import {
  applyPolledRunStatus,
  extractToolPayload,
  groupTurnRows,
  mergeConversationItemsIntoMessages,
  mergePendingRunsIntoMessages,
  upsertAgentRunStatusFromSocket,
  upsertToolUpdateFromSocket,
} from './chatMessageList.mappers';
import { linkPlaceholderToRun } from './message/runStatusSocketUpsert';
import type { MessageType } from './types';
import type { ChatMessage, PendingConversationRun } from '@/services/chatApi';

/**
 * Regression tests for the queue-first lifecycle event contract.
 *
 * The backend emits `agent_run_status` events whose `status` must match the
 * Agent Run doctype spelling (Queued/Started/Success/Failed). The mapper must
 * also tolerate the legacy lowercase spelling, and must render the final
 * assistant text from the success event's `response` payload.
 */

function pendingRun(runId: string): MessageType {
  return {
    key: runId,
    from: 'assistant',
    runStatus: 'Queued',
    versions: [{ id: runId, content: '' }],
  };
}

describe('upsertAgentRunStatusFromSocket', () => {
  it('applies canonical capitalized statuses', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'Started',
    });
    expect(next[0].runStatus).toBe('Started');
  });

  it('tolerates legacy lowercase statuses', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'started',
    });
    expect(next[0].runStatus).toBe('Started');
  });

  it('renders the final text from a lowercase success event payload', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'success',
      response: 'the final answer',
      agent_message_id: 'AM-1',
    });
    expect(next[0].runStatus).toBe('Success');
    expect(next[0].versions[0].content).toBe('the final answer');
  });

  it('marks the run failed and keeps the error message', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'failed',
      error: 'provider exploded',
    });
    expect(next[0].runStatus).toBe('Failed');
    expect(next[0].error).toBe('provider exploded');
  });

  it('clears an earlier failure when the run later succeeds (B-09)', () => {
    const failed = upsertAgentRunStatusFromSocket([pendingRun('AR-1')], {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'Failed',
      error: 'transient',
    });
    expect(failed[0].error).toBe('transient');
    const next = upsertAgentRunStatusFromSocket(failed, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'Success',
      response: 'recovered',
    });
    expect(next[0].runStatus).toBe('Success');
    expect(next[0].error).toBeUndefined();
  });

  it('clears an earlier failure when the run is pending again (B-09)', () => {
    const failed: MessageType[] = [{ ...pendingRun('AR-1'), runStatus: 'Failed', error: 'old' }];
    const next = upsertAgentRunStatusFromSocket(failed, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'Started',
    });
    expect(next[0].runStatus).toBe('Started');
    expect(next[0].error).toBeUndefined();
  });

  it('does not duplicate an already reconciled message on success', () => {
    const prev: MessageType[] = [
      {
        key: 'AM-1',
        from: 'assistant',
        versions: [{ id: 'AM-1', content: 'the final answer' }],
      },
    ];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'Success',
      response: 'the final answer',
      agent_message_id: 'AM-1',
    });
    expect(next).toHaveLength(1);
  });

  it('parks the run on Waiting Authentication and sets runtimeName from the event payload', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'Waiting Authentication',
      runtime_name: 'Claude Code (local)',
    });
    expect(next[0].runStatus).toBe('Waiting Authentication');
    expect(next[0].runtimeName).toBe('Claude Code (local)');
  });

  it('creates a new parked message for Waiting Authentication when no matching run exists yet', () => {
    const next = upsertAgentRunStatusFromSocket([], {
      type: 'agent_run_status',
      agent_run_id: 'AR-2',
      conversation_id: 'CONV-1',
      status: 'Waiting Authentication',
      runtime_name: 'Codex CLI',
    });
    expect(next).toHaveLength(1);
    expect(next[0].runStatus).toBe('Waiting Authentication');
    expect(next[0].runtimeName).toBe('Codex CLI');
  });

  it('tolerates the lowercase "waiting authentication" spelling', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      agent_run_id: 'AR-1',
      conversation_id: 'CONV-1',
      status: 'waiting authentication',
      runtime_name: 'Claude Code (local)',
    });
    expect(next[0].runStatus).toBe('Waiting Authentication');
  });

  it('ignores events without an agent_run_id', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = upsertAgentRunStatusFromSocket(prev, {
      type: 'agent_run_status',
      conversation_id: 'CONV-1',
      status: 'success',
    });
    expect(next).toBe(prev);
  });
});

describe('upsertToolUpdateFromSocket', () => {
  it('shows an Awaiting Approval tool as pending, never failed with an error', () => {
    for (const type of ['tool_call_completed', 'tool_call_failed'] as const) {
      const next = upsertToolUpdateFromSocket([pendingRun('AR-1')], {
        type,
        conversation_id: 'CONV-1',
        agent_run_id: 'AR-1',
        tool_call_id: 'call-ap',
        tool_name: 'create_todo',
        tool_status: 'Awaiting Approval',
        tool_result: { requires_confirmation: true, state: 'pending' },
      });
      const tool = (next[0].tools ?? [])[0];
      expect(tool.status).toBe('input-available');
      expect(tool.error).toBeUndefined();
    }
  });

  it('keeps two calls to the same tool within one run as separate tool cards', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];

    // First call to `web_search` starts.
    let next = upsertToolUpdateFromSocket(prev, {
      type: 'tool_call_started',
      conversation_id: 'CONV-1',
      agent_run_id: 'AR-1',
      tool_call_id: 'call-1',
      tool_name: 'web_search',
      tool_status: 'Queued',
      tool_args: { query: 'x' },
    });

    // Second call to the SAME tool starts with a different call id before
    // the first one completes (e.g. the model issues two searches in one turn).
    next = upsertToolUpdateFromSocket(next, {
      type: 'tool_call_started',
      conversation_id: 'CONV-1',
      agent_run_id: 'AR-1',
      tool_call_id: 'call-2',
      tool_name: 'web_search',
      tool_status: 'Queued',
      tool_args: { query: 'y' },
    });

    const tools = next[0].tools ?? [];
    expect(tools).toHaveLength(2);
    expect(tools.map((t) => t.tool_call_id).sort()).toEqual(['call-1', 'call-2']);

    // Completing the first call must update only that card, not the second.
    next = upsertToolUpdateFromSocket(next, {
      type: 'tool_call_completed',
      conversation_id: 'CONV-1',
      agent_run_id: 'AR-1',
      tool_call_id: 'call-1',
      tool_name: 'web_search',
      tool_status: 'Completed',
      tool_result: { output: 'result-x' },
    });

    const updatedTools = next[0].tools ?? [];
    expect(updatedTools).toHaveLength(2);
    const first = updatedTools.find((t) => t.tool_call_id === 'call-1');
    const second = updatedTools.find((t) => t.tool_call_id === 'call-2');
    expect(first?.status).toBe('output-available');
    expect(second?.status).not.toBe('output-available');
  });

  it('still reconciles an id-less completion event onto the tool card by name', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];

    const started = upsertToolUpdateFromSocket(prev, {
      type: 'tool_call_started',
      conversation_id: 'CONV-1',
      agent_run_id: 'AR-1',
      tool_call_id: 'call-1',
      tool_name: 'web_search',
      tool_status: 'Queued',
      tool_args: { query: 'x' },
    });

    // Legacy/incomplete event: no tool_call_id. It must update the existing
    // card by name rather than pushing a second, id-less duplicate.
    const completed = upsertToolUpdateFromSocket(started, {
      type: 'tool_call_completed',
      conversation_id: 'CONV-1',
      agent_run_id: 'AR-1',
      tool_name: 'web_search',
      tool_status: 'Completed',
      tool_result: { output: 'result-x' },
    });

    const tools = completed[0].tools ?? [];
    expect(tools).toHaveLength(1);
    expect(tools[0].status).toBe('output-available');
  });
});

describe('mergePendingRunsIntoMessages', () => {
  it('creates user and assistant bubbles from a Queued run when no messages exist', () => {
    const runs: PendingConversationRun[] = [
      { name: 'AR-1', status: 'Queued', prompt: 'hello', sequence: 1 },
    ];
    const next = mergePendingRunsIntoMessages([], runs, []);
    expect(next).toHaveLength(2);
    expect(next[0]).toMatchObject({ from: 'user', agentRunId: 'AR-1', versions: [{ content: 'hello' }] });
    expect(next[1]).toMatchObject({ key: 'AR-1', from: 'assistant', runStatus: 'Queued' });
  });

  it('skips runs already represented by a persisted assistant message', () => {
    const runs: PendingConversationRun[] = [
      { name: 'AR-1', status: 'Started', prompt: 'hello', sequence: 1 },
    ];
    const conversationItems: ChatMessage[] = [
      {
        id: 'AM-1',
        conversation: 'CONV-1',
        content: 'done',
        isAgent: true,
        agentRun: 'AR-1',
      },
    ];
    const next = mergePendingRunsIntoMessages([], runs, conversationItems);
    expect(next).toHaveLength(0);
  });

  it('is idempotent when pending assistant bubble already exists', () => {
    const runs: PendingConversationRun[] = [
      { name: 'AR-1', status: 'Started', prompt: 'hello', sequence: 1 },
    ];
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = mergePendingRunsIntoMessages(prev, runs, []);
    expect(next).toHaveLength(2);
    expect(next.filter((msg) => msg.key === 'AR-1')).toHaveLength(1);
    expect(next.find((msg) => msg.key === 'AR-1')?.runStatus).toBe('Started');
  });

  it('does not duplicate the user bubble when it already exists in conversation items', () => {
    const runs: PendingConversationRun[] = [
      { name: 'AR-1', status: 'Started', prompt: 'hello', sequence: 1 },
    ];
    const conversationItems: ChatMessage[] = [
      {
        id: 'UM-1',
        conversation: 'CONV-1',
        content: 'hello',
        isAgent: false,
      },
    ];
    const next = mergePendingRunsIntoMessages([], runs, conversationItems);
    expect(next).toHaveLength(1);
    expect(next[0]).toMatchObject({ key: 'AR-1', from: 'assistant', runStatus: 'Started' });
  });
});

describe('mergeConversationItemsIntoMessages', () => {
  it('keeps pending assistant bubbles during merge', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const conversationItems: ChatMessage[] = [
      {
        id: 'UM-1',
        conversation: 'CONV-1',
        content: 'hello',
        isAgent: false,
      },
    ];
    const next = mergeConversationItemsIntoMessages(prev, conversationItems, false);
    expect(next).toHaveLength(2);
    expect(next[1]).toMatchObject({ key: 'AR-1', runStatus: 'Queued' });
  });

  it('keeps user bubbles linked to an open run when user message is not persisted yet', () => {
    const prev: MessageType[] = [
      {
        key: 'user-temp',
        from: 'user',
        agentRunId: 'AR-1',
        versions: [{ id: 'user-temp', content: 'hello' }],
      },
      pendingRun('AR-1'),
    ];
    const conversationItems: ChatMessage[] = [];
    const next = mergeConversationItemsIntoMessages(prev, conversationItems, false);
    expect(next).toHaveLength(2);
    expect(next[0].agentRunId).toBe('AR-1');
  });

  it('drops hydrated user bubbles once the persisted user message is available', () => {
    const prev: MessageType[] = [
      {
        key: 'pending-user-AR-1',
        from: 'user',
        agentRunId: 'AR-1',
        versions: [{ id: 'pending-user-AR-1', content: 'hello' }],
      },
      pendingRun('AR-1'),
    ];
    const conversationItems: ChatMessage[] = [
      {
        id: 'UM-1',
        conversation: 'CONV-1',
        content: 'hello',
        isAgent: false,
        agentRun: 'AR-1',
      },
    ];
    const next = mergeConversationItemsIntoMessages(prev, conversationItems, false);
    expect(next).toHaveLength(2);
    expect(next[0].key).toBe('UM-1');
    expect(next.find((msg) => msg.key === 'pending-user-AR-1')).toBeUndefined();
  });

  it('maps agentRunId onto assistant messages from conversation items', () => {
    const conversationItems: ChatMessage[] = [
      {
        id: 'AM-1',
        conversation: 'CONV-1',
        content: 'assistant response',
        isAgent: true,
        agentRun: 'AR-100',
      },
    ];
    const next = mergeConversationItemsIntoMessages([], conversationItems, false);
    expect(next).toHaveLength(1);
    expect(next[0].from).toBe('assistant');
    expect(next[0].agentRunId).toBe('AR-100');
  });

  it('groups persisted tool-call-only items sharing an agent_run into one message', () => {
    // Each persisted "Tool Result" item is one Agent Message row (one per
    // tool call), same as a Hub Orchestrator turn that ran several builder
    // tools (fc_list_marketplace_apps, fc_site_options, fc_create_site, ...).
    const conversationItems: ChatMessage[] = [
      {
        id: 'AM-1',
        conversation: 'CONV-1',
        content: '',
        isAgent: true,
        agentRun: 'AR-1',
        kind: 'Tool Result',
        toolName: 'list_marketplace_apps',
        toolStatus: 'Completed',
      },
      {
        id: 'AM-2',
        conversation: 'CONV-1',
        content: '',
        isAgent: true,
        agentRun: 'AR-1',
        kind: 'Tool Result',
        toolName: 'site_options',
        toolStatus: 'Completed',
      },
      {
        id: 'AM-3',
        conversation: 'CONV-1',
        content: '',
        isAgent: true,
        agentRun: 'AR-1',
        kind: 'Tool Result',
        toolName: 'create_site',
        toolStatus: 'Completed',
      },
    ];
    const next = mergeConversationItemsIntoMessages([], conversationItems, false);
    expect(next).toHaveLength(1);
    expect(next[0].tools).toHaveLength(3);
    expect(next[0].tools?.map((t) => t.name)).toEqual([
      'list_marketplace_apps',
      'site_options',
      'create_site',
    ]);
  });

  it('does not group tool calls from different runs, and leaves the final text reply as its own message', () => {
    const conversationItems: ChatMessage[] = [
      {
        id: 'AM-1',
        conversation: 'CONV-1',
        content: '',
        isAgent: true,
        agentRun: 'AR-1',
        kind: 'Tool Result',
        toolName: 'list_marketplace_apps',
        toolStatus: 'Completed',
      },
      {
        id: 'AM-2',
        conversation: 'CONV-1',
        content: 'Here is what I built.',
        isAgent: true,
        agentRun: 'AR-1',
      },
      {
        id: 'AM-3',
        conversation: 'CONV-1',
        content: '',
        isAgent: true,
        agentRun: 'AR-2',
        kind: 'Tool Result',
        toolName: 'site_options',
        toolStatus: 'Completed',
      },
    ];
    const next = mergeConversationItemsIntoMessages([], conversationItems, false);
    expect(next).toHaveLength(3);
    expect(next[0].tools).toHaveLength(1);
    expect(next[1].versions[0].content).toBe('Here is what I built.');
    expect(next[2].tools).toHaveLength(1);
  });
});

describe('mergeConversationItemsIntoMessages tool_call_id', () => {
  const item = (toolCallId?: string) => ({
    id: 'AM-9', conversation: 'CONV-1', content: '{}', isAgent: true, agentRun: 'AR-9', kind: 'Tool Result',
    toolName: 'send_whatsapp_template', toolStatus: 'Completed', toolCallId,
  });
  it('uses the persisted model call id when the history row has one', () => {
    const next = mergeConversationItemsIntoMessages([], [item('call_abc')], false);
    expect(next[0].tools?.[0].tool_call_id).toBe('call_abc');
  });
  it('falls back to a temp id for older rows without one', () => {
    const next = mergeConversationItemsIntoMessages([], [item(undefined)], false);
    expect(next[0].tools?.[0].tool_call_id).toBe('temp-AM-9-send_whatsapp_template');
  });
});

describe('applyPolledRunStatus', () => {
  it('transitions a pending run to Started', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = applyPolledRunStatus(
      prev,
      {
        success: true,
        queued: true,
        status: 'Started',
        agent_run_id: 'AR-1',
        conversation_id: 'CONV-1',
      },
      'CONV-1'
    );
    expect(next[0].runStatus).toBe('Started');
  });

  it('applies Success content and reconciles the bubble to the persisted message id', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = applyPolledRunStatus(
      prev,
      {
        success: true,
        queued: false,
        status: 'Success',
        response: 'polled answer',
        agent_run_id: 'AR-1',
        conversation_id: 'CONV-1',
        agent_message_id: 'AM-9',
      },
      'CONV-1'
    );
    expect(next).toHaveLength(1);
    expect(next[0].key).toBe('AM-9');
    expect(next[0].runStatus).toBeUndefined();
    expect(next[0].versions[0].id).toBe('AM-9');
    expect(next[0].versions[0].content).toBe('polled answer');
  });

  it('keeps the run-keyed bubble when Success has no agent_message_id', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = applyPolledRunStatus(
      prev,
      {
        success: true,
        queued: false,
        status: 'Success',
        response: 'polled answer',
        agent_run_id: 'AR-1',
        conversation_id: 'CONV-1',
        agent_message_id: null,
      },
      'CONV-1'
    );
    expect(next[0].key).toBe('AR-1');
    expect(next[0].runStatus).toBe('Success');
    expect(next[0].versions[0].content).toBe('polled answer');
  });

  it('marks the run Failed with the backend error string', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = applyPolledRunStatus(
      prev,
      {
        success: true,
        queued: false,
        status: 'Failed',
        error: 'worker died',
        agent_run_id: 'AR-1',
        conversation_id: 'CONV-1',
      },
      'CONV-1'
    );
    expect(next[0].runStatus).toBe('Failed');
    expect(next[0].error).toBe('worker died');
  });

  it('ignores payloads from a different conversation', () => {
    const prev: MessageType[] = [pendingRun('AR-1')];
    const next = applyPolledRunStatus(
      prev,
      {
        success: true,
        queued: false,
        status: 'Success',
        response: 'nope',
        agent_run_id: 'AR-1',
        conversation_id: 'CONV-2',
        agent_message_id: 'AM-9',
      },
      'CONV-1'
    );
    expect(next).toBe(prev);
  });
});

describe('extractToolPayload (U-21)', () => {
  it('keeps only the payload after the Tool Result marker', () => {
    expect(
      extractToolPayload('Requesting Tool: test_echo\nArguments: {"topic": "alpha"}\n\n**Tool Result:**\n{"echo": "alpha"}')
    ).toBe('{"echo": "alpha"}');
  });

  it('leaves content without the marker untouched', () => {
    expect(extractToolPayload('plain result')).toBe('plain result');
    expect(extractToolPayload(undefined)).toBeUndefined();
  });

  it('never leaves a literal ** marker in a mapped tool result', () => {
    const items: ChatMessage[] = [
      {
        id: 'AM-1',
        conversation: 'CONV-1',
        content: 'Requesting Tool: test_echo\n\n**Tool Result:**\n{"echo": "alpha"}',
        isAgent: true,
        kind: 'Tool Result',
        toolName: 'test_echo',
        toolStatus: 'Completed',
        toolArgs: '{"topic":"alpha"}',
      },
    ];
    const [message] = mergeConversationItemsIntoMessages([], items);
    expect(message.tools?.[0].result).toBe('{"echo": "alpha"}');
    expect(message.tools?.[0].parameters).toEqual({ topic: 'alpha' });
  });
});

describe('groupTurnRows (U-03)', () => {
  const user = (key: string): MessageType => ({ key, from: 'user', versions: [{ id: key, content: 'q' }] });
  const toolRow = (key: string): MessageType => ({
    key,
    from: 'assistant',
    kind: 'Tool Result',
    versions: [{ id: key, content: 'narrative' }],
    tools: [{ tool_call_id: key, name: 't', description: 't', status: 'output-available', parameters: {}, result: '{}', error: undefined }],
  });
  const answer = (key: string): MessageType => ({ key, from: 'assistant', versions: [{ id: key, content: 'a' }] });

  it('keeps tool rows together with the answer that follows them', () => {
    expect(groupTurnRows([user('u1'), toolRow('t1'), toolRow('t2'), answer('a1'), user('u2'), answer('a2')])).toEqual([
      [0],
      [1, 2, 3],
      [4],
      [5],
    ]);
  });

  it('leaves tool rows alone when the run has no answer yet', () => {
    expect(groupTurnRows([user('u1'), toolRow('t1')])).toEqual([[0], [1]]);
  });
});

describe('message attachments (V3-08)', () => {
  const userItem = (over: Partial<ChatMessage> = {}): ChatMessage => ({
    id: 'MSG-1',
    conversation: 'C1',
    content: 'look at this',
    isAgent: false,
    ...over,
  });

  it('maps a linked image File to a thumbnail attachment after reload', () => {
    const [msg] = mergeConversationItemsIntoMessages(
      [],
      [userItem({ attachment: { name: 'cat.png', url: '/private/files/cat.png' } })],
    );
    expect(msg.attachment).toEqual({
      name: 'cat.png',
      label: 'Image',
      previewUrl: '/private/files/cat.png',
    });
  });

  it('maps a non-image File to a chip without a preview url', () => {
    const [msg] = mergeConversationItemsIntoMessages(
      [],
      [userItem({ attachment: { name: 'report.pdf', url: '/private/files/report.pdf' } })],
    );
    expect(msg.attachment?.label).toBe('PDF');
    expect(msg.attachment?.previewUrl).toBeUndefined();
  });

  it('keeps the optimistic attachment when the server row has no linked file yet', () => {
    const optimistic: MessageType = {
      key: 'user-123',
      from: 'user',
      versions: [{ id: 'user-123', content: 'look at this' }],
      attachment: { name: 'cat.png', label: 'Image', previewUrl: 'blob:local' },
    };
    const merged = mergeConversationItemsIntoMessages([optimistic], [userItem()]);
    expect(merged.find((m) => m.key === 'MSG-1')?.attachment?.previewUrl).toBe('blob:local');
  });

  it('does not copy an attachment onto an unrelated later message', () => {
    const earlier: MessageType = {
      key: 'MSG-0',
      from: 'user',
      versions: [{ id: 'MSG-0', content: 'look at this' }],
      attachment: { name: 'cat.png', label: 'Image' },
    };
    const merged = mergeConversationItemsIntoMessages([earlier], [userItem()]);
    expect(merged.find((m) => m.key === 'MSG-1')?.attachment).toBeUndefined();
  });
});

describe('multi-file send renders one bubble (T-319)', () => {
  const item = (id: string, content: string, att?: string): ChatMessage => ({
    id,
    conversation: 'C1',
    content,
    isAgent: false,
    ...(att ? { attachment: { name: att, url: `/private/files/${att}` } } : {}),
  });
  it('folds file-only follow-up messages into the first user bubble', () => {
    const out = mergeConversationItemsIntoMessages(
      [],
      [item('M1', 'compare these', 'a.png'), item('M2', '📎 b.png', 'b.png'), item('M3', '📎 c.pdf', 'c.pdf')],
    );
    expect(out).toHaveLength(1);
    expect(out[0].attachment?.name).toBe('a.png');
    expect(out[0].moreAttachments?.map((a) => a.name)).toEqual(['b.png', 'c.pdf']);
  });
  it('keeps a separate user turn that has its own text', () => {
    const out = mergeConversationItemsIntoMessages(
      [],
      [item('M1', 'one', 'a.png'), item('M2', 'two', 'b.png')],
    );
    expect(out).toHaveLength(2);
  });
});

describe('mergeConversationItemsIntoMessages: streamed bubble and persisted reply', () => {
  const tool = {
    tool_call_id: 'call-1',
    name: 'r8_confirm_todo',
    description: 'r8_confirm_todo',
    status: 'output-available' as const,
    parameters: {},
    result: '',
    error: undefined,
  };

  it('shows the assistant text once when the run-keyed bubble (with tools) meets the persisted message', () => {
    const prev: MessageType[] = [
      { key: 'AR-1', from: 'assistant', agentRunId: 'AR-1', versions: [{ id: 'AR-1', content: 'I added the todo.' }], tools: [tool] },
    ];
    const items: ChatMessage[] = [
      { id: 'AM-9', conversation: 'C', content: 'I added the todo.', isAgent: true, agentRun: 'AR-1' },
    ];
    for (const transition of [false, true]) {
      const next = mergeConversationItemsIntoMessages(prev, items, transition);
      const withText = next.filter((m) => m.versions[0]?.content === 'I added the todo.');
      expect(withText).toHaveLength(1);
      expect(withText[0].key).toBe('AM-9');
      expect(withText[0].tools?.map((t) => t.tool_call_id)).toEqual(['call-1']);
    }
  });

  it('keeps a tool-bearing bubble whose text differs from the persisted message', () => {
    const prev: MessageType[] = [
      { key: 'AR-1', from: 'assistant', agentRunId: 'AR-1', versions: [{ id: 'AR-1', content: 'draft' }], tools: [tool] },
    ];
    const items: ChatMessage[] = [
      { id: 'AM-9', conversation: 'C', content: 'other text', isAgent: true, agentRun: 'AR-1' },
    ];
    const next = mergeConversationItemsIntoMessages(prev, items, false);
    expect(next.map((m) => m.key).sort()).toEqual(['AM-9', 'AR-1']);
  });
});

describe('mergeConversationItemsIntoMessages with a live tool bubble', () => {
  const tool = (id: string) => ({ tool_call_id: id, name: 'frappe_get_record', description: 'x', status: 'output-available' as const, parameters: {} });
  const row = (id: string, tc: string) =>
    ({ id, conversation: 'C', content: 'res', isAgent: true, agentRun: 'AR-1', kind: 'Tool Result', toolName: 'frappe_get_record', toolCallId: tc, toolStatus: 'Completed' }) as unknown as ChatMessage;
  const live = (content: string): MessageType[] => [
    { key: 'AR-1', from: 'assistant', versions: [{ id: 'AR-1', content }], tools: [tool('tc1'), tool('tc2')] } as MessageType,
  ];

  it('shows a run\'s tool calls once when the persisted rows arrive after an approval refresh', () => {
    const next = mergeConversationItemsIntoMessages(live(''), [row('M1', 'tc1'), row('M2', 'tc2')], false);
    expect(next.filter((m) => m.tools?.length)).toHaveLength(1);
    expect(next.flatMap((m) => m.tools ?? []).map((t) => t.tool_call_id)).toEqual(['tc1', 'tc2']);
  });

  it('keeps the live bubble text but not its duplicate tools', () => {
    const next = mergeConversationItemsIntoMessages(live('Working on it'), [row('M1', 'tc1'), row('M2', 'tc2')], false);
    expect(next.filter((m) => m.tools?.length)).toHaveLength(1);
    expect(next.some((m) => m.key === 'AR-1' && !m.tools)).toBe(true);
  });

  it('keeps live calls the persisted rows do not have yet', () => {
    const next = mergeConversationItemsIntoMessages(live(''), [row('M1', 'tc1')], false);
    expect(next.find((m) => m.key === 'AR-1')?.tools?.map((t) => t.tool_call_id)).toEqual(['tc2']);
  });
});

describe('mergeConversationItemsIntoMessages: approval follow-up order and ids', () => {
  const liveTool = (id: string, parameters: Record<string, unknown> = { name: 'A' }) =>
    ({ tool_call_id: id, name: 'frappe_create_doc', description: 'x', status: 'output-available' as const, parameters, result: undefined, error: undefined });
  const stored = (id: string, tc: string, args: string) =>
    ({ id, conversation: 'C', content: 'res', isAgent: true, agentRun: 'AR-1', kind: 'Tool Result', toolName: 'frappe_create_doc', toolCallId: tc, toolArgs: args, toolStatus: 'Completed' }) as unknown as ChatMessage;

  it('keeps the live answer above the persisted follow-up of the same run', () => {
    const prev: MessageType[] = [
      { key: 'AR-1', from: 'assistant', agentRunId: 'AR-1', versions: [{ id: 'AR-1', content: 'I need approval.' }], tools: [liveTool('call_1')] },
    ];
    const items: ChatMessage[] = [
      { id: 'U1', conversation: 'C', content: 'do it', isAgent: false, agentRun: 'AR-1' },
      { id: 'F1', conversation: 'C', content: 'The action was denied.', isAgent: true, agentRun: 'AR-1', kind: 'Message' },
    ];
    const keys = mergeConversationItemsIntoMessages(prev, items, false).map((m) => m.key);
    expect(keys).toEqual(['U1', 'AR-1', 'F1']);
  });

  it('shows the tool group once when the live id differs from the stored id', () => {
    const prev: MessageType[] = [
      { key: 'AR-1', from: 'assistant', agentRunId: 'AR-1', versions: [{ id: 'AR-1', content: '' }], tools: [liveTool('call_1'), liveTool('call_2', { name: 'B' })] },
    ];
    const items = [stored('M1', 'ATC-1', '{"name":"A"}'), stored('M2', 'ATC-2', '{"name":"B"}')];
    const next = mergeConversationItemsIntoMessages(prev, items, false);
    expect(next.filter((m) => m.tools?.length)).toHaveLength(1);
    expect(next.flatMap((m) => m.tools ?? [])).toHaveLength(2);
  });
});

describe('mergeConversationItemsIntoMessages: live shapes captured after Approve (RFS-143)', () => {
  // Shapes captured from a real chat: the live bubble was re-keyed to the persisted answer row, its calls came from
  // the socket (the completed events carry no arguments, create_document stayed "input-available" in the tool row).
  const schemaCall = { tool_call_id: 'call_SCHEMA', name: 'get_doctype_schema', description: 'get_doctype_schema', status: 'output-available' as const, parameters: {}, result: '{"module":"Selling"}', error: undefined };
  const createRunning = { tool_call_id: 'call_CREATE', name: 'create_document', description: 'create_document', status: 'input-available' as const, parameters: { doctype: 'Customer', data: { customer_name: 'R7 approve 2' } }, result: undefined, error: undefined };
  const createDone = { ...createRunning, status: 'output-available' as const, parameters: {}, result: '{"denied":true,"id":"ATC-1"}', error: undefined };
  const toolRow = (id: string, name: string, tc: string, args: string, status: string) =>
    ({ id, conversation: 'C', content: `Requesting Tool: ${name}`, isAgent: true, agentRun: 'AR-1', kind: 'Tool Result', toolName: name, toolCallId: tc, toolArgs: args, toolStatus: status }) as unknown as ChatMessage;

  it('shows one tool group and the finished state of the approved call', () => {
    const prev: MessageType[] = [
      { key: 'M-schema', from: 'assistant', agentRunId: 'AR-1', kind: 'Tool Result', versions: [{ id: 'M-schema', content: '' }], tools: [schemaCall, createRunning] },
      { key: 'M-answer', from: 'assistant', agentRunId: 'AR-1', kind: 'Message', versions: [{ id: 'M-answer', content: 'Please approve.' }], tools: [schemaCall, createDone] },
    ];
    const items: ChatMessage[] = [
      { id: 'U1', conversation: 'C', content: 'create it', isAgent: false, agentRun: 'AR-1' } as ChatMessage,
      toolRow('M-schema', 'get_doctype_schema', 'call_SCHEMA', '{"doctype": "Customer"}', 'Completed'),
      toolRow('M-create', 'create_document', 'call_CREATE', '{"doctype": "Customer", "data": {"customer_name": "R7 approve 2"}}', 'Completed'),
      { id: 'M-answer', conversation: 'C', content: 'Please approve.', isAgent: true, agentRun: 'AR-1', kind: 'Message' } as ChatMessage,
      { id: 'F1', conversation: 'C', content: 'The action was approved and has been done.', isAgent: true, agentRun: 'AR-1', kind: 'Message' } as ChatMessage,
    ];
    const next = mergeConversationItemsIntoMessages(prev, items, false);
    expect(next.filter((m) => m.tools?.length)).toHaveLength(1);
    const calls = next.flatMap((m) => m.tools ?? []);
    expect(calls.map((t) => t.tool_call_id)).toEqual(['call_SCHEMA', 'call_CREATE']);
    expect(calls[1].status).toBe('output-available');
    expect(next.find((m) => m.key === 'M-answer')?.tools).toBeUndefined();
  });
});

describe('linkPlaceholderToRun', () => {
  const placeholder: MessageType = { key: 'assistant-1', from: 'assistant', versions: [{ id: 'assistant-1', content: '' }] };
  const user: MessageType = { key: 'user-1', from: 'user', agentRunId: 'AR-1', versions: [{ id: 'user-1', content: 'hi' }] };
  const event = (status: string, response?: string) => ({
    type: 'agent_run_status', agent_run_id: 'AR-1', conversation_id: 'C1', status, response,
  });

  it('turns the placeholder into the queued run', () => {
    const [, bubble] = linkPlaceholderToRun([user, placeholder], 'assistant-1', 'AR-1');
    expect(bubble).toMatchObject({ key: 'AR-1', runStatus: 'Queued' });
  });

  it('leaves one bubble, and no running one, when the socket was faster than the answer to the request', () => {
    let list = upsertAgentRunStatusFromSocket([user, placeholder], event('Queued'));
    list = linkPlaceholderToRun(list, 'assistant-1', 'AR-1');
    for (const e of [event('Started'), event('Success', 'done')]) list = upsertAgentRunStatusFromSocket(list, e);
    expect(list.map((m) => [m.key, m.runStatus])).toEqual([['user-1', undefined], ['AR-1', 'Success']]);
    expect(list[1].versions[0].content).toBe('done');
  });

  it('keeps a run that already ended', () => {
    const list = upsertAgentRunStatusFromSocket([user, placeholder], event('Success', 'done'));
    expect(linkPlaceholderToRun(list, 'assistant-1', 'AR-1').map((m) => m.runStatus)).toEqual([undefined, 'Success']);
  });
});
