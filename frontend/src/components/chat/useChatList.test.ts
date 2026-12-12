import { describe, expect, it } from 'vitest';
import { buildChatListFilters } from './useChatList';

describe('buildChatListFilters', () => {
  it('excludes archived/trashed conversations', () => {
    const f = buildChatListFilters({}) as unknown[][];
    const status = f.find((x) => x[0] === 'status');
    expect(status?.[1]).toBe('not in');
    expect(status?.[2]).toEqual(expect.arrayContaining(['Archived', 'Trashed']));
  });

  it('adds project but no agent filter when scoped to a project', () => {
    const f = buildChatListFilters({ project: 'P1' }) as unknown[][];
    expect(f).toContainEqual(['project', '=', 'P1']);
    expect(f.some((x) => x[0] === 'agent')).toBe(false);
  });
});
