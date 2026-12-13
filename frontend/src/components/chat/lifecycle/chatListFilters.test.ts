import { describe, expect, it } from 'vitest';
import { buildChatListFilters } from './chatListFilters';

describe('buildChatListFilters', () => {
  it('excludes archived/trashed conversations', () => {
    const f = buildChatListFilters({ channels: ['Chat'] });
    const status = f.find((x) => x[0] === 'status');
    expect(status?.[1]).toBe('not in');
    expect(status?.[2]).toEqual(expect.arrayContaining(['Archived', 'Trashed']));
  });

  it('adds project but no agent filter when scoped to a project', () => {
    const f = buildChatListFilters({ project: 'P1', channels: ['Chat'] });
    expect(f).toContainEqual(['project', '=', 'P1']);
    expect(f.some((x) => x[0] === 'agent')).toBe(false);
  });

  it('adds a title search and an agent filter', () => {
    const f = buildChatListFilters({ search: 'plan', agent: 'A1', channels: ['Chat'] });
    expect(f).toContainEqual(['title', 'like', '%plan%']);
    expect(f).toContainEqual(['agent', '=', 'A1']);
  });
});
