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
