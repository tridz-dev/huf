import { describe, expect, it } from 'vitest';
import { addStreamToolCall, attachDecisionTrace, isDecideToolName, streamToolHandlers, hideCitationMarkers, settleStreamTools, toolTitle } from './streamTools';

describe('stream tool rows', () => {
  it('adds a running row, dedupes by id, and parses arguments', () => {
    const a = addStreamToolCall(undefined, { id: 'c1', function: { name: 'knowledge_search_tool', arguments: '{"query":"x"}' } }, 100);
    expect(a).toHaveLength(1);
    expect(a[0]).toMatchObject({ status: 'input-available', parameters: { query: 'x' }, startedAt: 100 });
    expect(addStreamToolCall(a, { id: 'c1', function: { name: 'knowledge_search_tool' } })).toBe(a);
    expect(addStreamToolCall(a, {})).toBe(a);
  });
  it('settles running rows to done with a duration', () => {
    const a = addStreamToolCall(undefined, { id: 'c1', function: { name: 't' } }, 100);
    const done = settleStreamTools(a, 350)!;
    expect(done[0]).toMatchObject({ status: 'output-available', durationMs: 250 });
    expect(settleStreamTools(done)).toBe(done);
  });
  it('titles a running knowledge search in plain language', () => {
    expect(toolTitle('knowledge_search_tool', 'input-available')).toBe('Searching knowledge...');
    expect(toolTitle('knowledge_search_tool', 'output-available')).toBe('knowledge_search_tool');
    expect(toolTitle('other', 'input-available')).toBe('other');
  });
  it('hides citation markers but not code or links', () => {
    expect(hideCitationMarkers('Rates rose [1] and fell [2].')).toBe('Rates rose and fell.');
    expect(hideCitationMarkers('See [1')).toBe('See');
    expect(hideCitationMarkers('use `a[1]` and [x](y)')).toBe('use `a[1]` and [x](y)');
  });
});

describe('attachDecisionTrace', () => {
  const trace = { decision_call: 'DC-0002', policy: 'p', outcome: 'answered' };
  it('attaches the trace to the newest decision row without a result', () => {
    const tools = [
      { tool_call_id: 'a', name: 'decide_tool', description: '', status: 'output-available', parameters: {}, result: { ok: 1 } },
      { tool_call_id: 'b', name: 'decide_tool', description: '', status: 'input-available', parameters: {}, result: undefined },
    ] as unknown as NonNullable<Parameters<typeof attachDecisionTrace>[0]>;
    const next = attachDecisionTrace(tools, trace) ?? [];
    expect(JSON.parse(next[1].result as string)).toEqual({ decision_trace: trace });
    expect(next[0]).toBe(tools[0]);
  });

  it('leaves tools untouched when there is no decision row or no trace', () => {
    const tools = [{ tool_call_id: 'x', name: 'knowledge_search_tool', description: '', status: 'input-available', parameters: {}, result: undefined }] as unknown as NonNullable<Parameters<typeof attachDecisionTrace>[0]>;
    expect(attachDecisionTrace(tools, trace)).toBe(tools);
    expect(attachDecisionTrace(undefined, trace)).toBeUndefined();
    expect(attachDecisionTrace(tools, null)).toBe(tools);
  });
});

describe('decide tool dispatch', () => {
  it('knows the real decide_<policy> tool names only', () => {
    expect(isDecideToolName('decide_route_ticket')).toBe(true);
    expect(isDecideToolName('knowledge_search_tool')).toBe(false);
    expect(isDecideToolName('undecided')).toBe(false);
  });
  it('onDecisionTrace attaches the trace to the pending decide row', () => {
    let tools = [{ tool_call_id: 'a', name: 'decide_route_ticket', description: '', status: 'input-available', parameters: {}, result: undefined }] as unknown as NonNullable<Parameters<typeof attachDecisionTrace>[0]>;
    const h = streamToolHandlers((fn) => { tools = fn(tools) as typeof tools; });
    h.onDecisionTrace({ policy: 'route-ticket' });
    expect(JSON.parse(tools[0].result as string)).toEqual({ decision_trace: { policy: 'route-ticket' } });
  });
});
