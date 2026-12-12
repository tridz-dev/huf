// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getAgentKnownSources, type KnownSource } from '@/services/knowledge/agentKnownSourcesApi';
import { useAgentKnows } from './useAgentKnows';

vi.mock('@/services/knowledge/agentKnownSourcesApi', () => ({ getAgentKnownSources: vi.fn() }));
const fetchSources = vi.mocked(getAgentKnownSources);
const sources: KnownSource[] = [{ name: 'visible', mode: 'Optional' }];

describe('useAgentKnows', () => {
  beforeEach(() => fetchSources.mockReset());

  it('ignores a late result from the previous agent and clears on deselection', async () => {
    let resolveOlder!: (value: KnownSource[]) => void;
    fetchSources.mockImplementationOnce(() => new Promise((resolve) => { resolveOlder = resolve; }));
    fetchSources.mockResolvedValueOnce(sources);
    const { result, rerender } = renderHook<KnownSource[], { agent?: string }>(({ agent }) => useAgentKnows(agent), {
      initialProps: { agent: 'older' },
    });

    rerender({ agent: 'current' });
    await waitFor(() => expect(result.current).toEqual(sources));
    await act(async () => resolveOlder([{ name: 'older-source', mode: 'Mandatory' }]));
    expect(result.current).toEqual(sources);
    rerender({});
    expect(result.current).toEqual([]);
    expect(fetchSources).toHaveBeenCalledTimes(2);
  });

  it('allows a fresh request after failure and remount', async () => {
    fetchSources.mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValueOnce(sources);
    const first = renderHook(() => useAgentKnows('agent'));
    await act(async () => {});
    expect(first.result.current).toEqual([]);
    first.unmount();

    const next = renderHook(() => useAgentKnows('agent'));
    await waitFor(() => expect(next.result.current).toEqual(sources));
    expect(fetchSources).toHaveBeenCalledTimes(2);
  });
});
