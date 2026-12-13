import { describe, expect, it } from 'vitest';
import { dropRepliesAfterLastUser, dropSupersededMarkers, isLastUserTurn } from './regenerateTurn';
import type { MessageType } from '../types';

const m = (key: string, from: 'user' | 'assistant', content = '', extra: Partial<MessageType> = {}): MessageType =>
  ({ key, from, versions: [{ id: key, content }], ...extra }) as MessageType;

describe('regenerateTurn', () => {
  it('knows the last user turn', () => {
    const list = [m('u1', 'user', 'a'), m('a1', 'assistant', 'x'), m('u2', 'user', ' b '), m('a2', 'assistant', 'y')];
    expect(isLastUserTurn(list, 'b')).toBe(true);
    expect(isLastUserTurn(list, 'a')).toBe(false);
    expect(isLastUserTurn([], 'a')).toBe(false);
  });

  it('drops the reply after the last user message only', () => {
    const list = [m('u1', 'user', 'a'), m('a1', 'assistant', 'x'), m('u2', 'user', 'b'), m('t', 'assistant'), m('a2', 'assistant', 'y')];
    expect(dropRepliesAfterLastUser(list).map((x) => x.key)).toEqual(['u1', 'a1', 'u2']);
  });

  it('drops an older failed marker once another run answers the turn', () => {
    const list = [
      m('u', 'user', 'a'),
      m('failed-R1', 'assistant', '', { agentRunId: 'R1', error: 'boom' }),
      m('R2', 'assistant', 'ok', { agentRunId: 'R2' }),
    ];
    expect(dropSupersededMarkers(list).map((x) => x.key)).toEqual(['u', 'R2']);
  });

  it('keeps a marker next to its own run rows and when it is alone', () => {
    const own = [m('u', 'user', 'a'), m('tool', 'assistant', '', { agentRunId: 'R1' }), m('failed-R1', 'assistant', '', { agentRunId: 'R1' })];
    expect(dropSupersededMarkers(own)).toBe(own);
    const alone = [m('u', 'user', 'a'), m('cancelled-R1', 'assistant', '', { agentRunId: 'R1' })];
    expect(dropSupersededMarkers(alone)).toBe(alone);
  });

  it('keeps markers of earlier turns', () => {
    const list = [m('u1', 'user', 'a'), m('failed-R1', 'assistant', '', { agentRunId: 'R1' }), m('u2', 'user', 'b'), m('a2', 'assistant', 'ok', { agentRunId: 'R2' })];
    expect(dropSupersededMarkers(list)).toBe(list);
  });
});
