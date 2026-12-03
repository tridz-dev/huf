import { describe, expect, it } from 'vitest';
import { summarizeToolGroup } from './toolGroupSummary';

describe('summarizeToolGroup', () => {
  it('shows knowledge tools as a plain search count, not function names', () => {
    const s = summarizeToolGroup(['get_knowledge_sources_tool', 'knowledge_search_tool', 'knowledge_search_tool']);
    expect(s).toEqual({ title: 'Searched knowledge', detail: '2 searches' });
  });
  it('keeps other tool groups as they were', () => {
    expect(summarizeToolGroup(['a', 'a', 'b'])).toEqual({ title: 'Ran 3 tools', detail: 'a ×2, b ×1' });
  });
});
