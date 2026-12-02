// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MAX_QUERY_CHARS } from './playgroundLogic';
import { usePlayground } from './usePlayground';

vi.mock('@/services/knowledge/insightsApi', () => ({ playgroundSearch: vi.fn() }));

describe('usePlayground query limit', () => {
  it('cuts typed, pasted and initial text at the limit', () => {
    const { result } = renderHook(() => usePlayground('KS', 'y'.repeat(5000)));
    expect(result.current.query).toHaveLength(MAX_QUERY_CHARS);
    act(() => result.current.setQuery('x'.repeat(MAX_QUERY_CHARS + 50)));
    expect(result.current.query).toHaveLength(MAX_QUERY_CHARS);
  });
});
