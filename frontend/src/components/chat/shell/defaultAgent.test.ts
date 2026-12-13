import { describe, expect, it } from 'vitest';
import { pickDefaultChatAgent } from './defaultAgent';

const agents = [{ name: 'A' }, { name: 'B' }, { name: 'Hub Orchestrator' }];

describe('pickDefaultChatAgent', () => {
  it('prefers the last used agent when still permitted', () => {
    expect(pickDefaultChatAgent(agents, 'B', 'Hub Orchestrator')).toBe('B');
  });
  it('ignores a last used agent that is no longer permitted', () => {
    expect(pickDefaultChatAgent(agents, 'Gone', 'Hub Orchestrator')).toBe('Hub Orchestrator');
  });
  it('falls back to the first permitted agent', () => {
    expect(pickDefaultChatAgent([{ name: 'X' }, { name: 'Y' }], null, 'Hub Orchestrator')).toBe('X');
  });
  it('returns null when nothing is permitted', () => {
    expect(pickDefaultChatAgent([], 'A')).toBeNull();
  });
});

import { beforeEach, vi } from 'vitest';
import { resetDefaultChatAgentCache, resolveDefaultChatAgent } from './defaultAgent';

describe('resolveDefaultChatAgent', () => {
  beforeEach(() => {
    resetDefaultChatAgentCache();
    const store = new Map<string, string>();
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => void store.set(k, v),
      },
    });
  });

  it('prefers Hub Orchestrator over list order when nothing was used before', async () => {
    const list = vi.fn().mockResolvedValue([{ name: 'E2E Restricted Agent' }, { name: 'Hub Orchestrator' }]);
    expect(await resolveDefaultChatAgent(list)).toBe('Hub Orchestrator');
  });

  it('never returns an agent the user cannot chat with', async () => {
    window.localStorage.setItem('huf.chat.last-agent', 'Secret');
    const list = vi.fn().mockResolvedValue([{ name: 'E2E Restricted Agent' }]);
    expect(await resolveDefaultChatAgent(list)).toBe('E2E Restricted Agent');
  });

  it('returns null when no agent is permitted', async () => {
    expect(await resolveDefaultChatAgent(() => Promise.resolve([]))).toBeNull();
  });

  it('shares one fetch between header, welcome card and composer', async () => {
    const list = vi.fn().mockResolvedValue([{ name: 'A' }]);
    const [a, b, c] = await Promise.all([1, 2, 3].map(() => resolveDefaultChatAgent(list)));
    expect([a, b, c]).toEqual(['A', 'A', 'A']);
    expect(list).toHaveBeenCalledTimes(1);
  });
});
