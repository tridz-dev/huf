import { describe, expect, it } from 'vitest';
import type { ChatListItem } from '@/services/chatApi';
import { partitionRailChats } from './railLists';

const chat = (id: string, agent: string): ChatListItem => ({ id, title: id, agent });

describe('partitionRailChats', () => {
  it('keeps chats from all agents in Recents', () => {
    const { recents } = partitionRailChats([chat('a', 'x'), chat('b', 'y')], []);
    expect(recents.map((c) => c.id)).toEqual(['a', 'b']);
  });

  it('never lists a pinned chat in Recents, whatever its agent', () => {
    const pinned = [chat('b', 'y')];
    const { pinned: p, recents } = partitionRailChats([chat('a', 'x'), chat('b', 'y')], pinned);
    expect(p).toEqual(pinned);
    expect(recents.map((c) => c.id)).toEqual(['a']);
  });

  it('drops duplicate ids', () => {
    expect(partitionRailChats([chat('a', 'x'), chat('a', 'x')], []).recents).toHaveLength(1);
  });
});
