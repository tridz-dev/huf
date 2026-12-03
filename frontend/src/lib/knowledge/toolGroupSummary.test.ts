import { describe, expect, it } from 'vitest';
import { isPlainToolTitle, isInternalKnowledgeTool, plainToolName, summarizeToolGroup } from './toolGroupSummary';

describe('summarizeToolGroup', () => {
  it('shows knowledge tools as a plain search count, not function names', () => {
    const s = summarizeToolGroup(['get_knowledge_sources_tool', 'knowledge_search_tool', 'knowledge_search_tool']);
    expect(s).toEqual({ title: 'Searched knowledge', detail: '2 searches' });
  });
  it('keeps other tool groups as they were', () => {
    expect(summarizeToolGroup(['a', 'a', 'b'])).toEqual({ title: 'Ran 3 tools', detail: 'a ×2, b ×1' });
  });
});

describe('plainToolName', () => {
  it('hides internal knowledge tool names', () => {
    expect(plainToolName('knowledge_search_tool')).toBe('Searched knowledge');
    expect(plainToolName('send_email')).toBe('send_email');
    expect(isInternalKnowledgeTool('get_knowledge_sources_tool')).toBe(true);
  });
});

describe('isPlainToolTitle', () => {
  it('keeps plain titles out of monospace', () => {
    expect(isPlainToolTitle('Searched knowledge')).toBe(true);
    expect(isPlainToolTitle('my_tool')).toBe(false);
    expect(isPlainToolTitle(undefined)).toBe(false);
  });
});
