import { describe, expect, it } from 'vitest';
import { addStreamToolCall, hideCitationMarkers, settleStreamTools, toolTitle } from './streamTools';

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
