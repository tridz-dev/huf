import { describe, expect, it, vi } from 'vitest';
vi.mock('dompurify', () => ({ default: { sanitize: (s: string) => s } }));
import { lifecycleActionsFor, runConversationAction, TARGET_STATUS } from './conversationActions';
import { buildChatListFilters } from './chatListFilters';

describe('runConversationAction', () => {
  it('toasts the server message and returns false when the call fails', async () => {
    const notify = { error: vi.fn() };
    const err = Object.assign(new Error('boom'), {
      _server_messages: JSON.stringify([JSON.stringify({ message: 'Retention policy forbids this' })]),
    });
    const ok = await runConversationAction(() => Promise.reject(err), 'Could not pin conversation', notify as never);
    expect(ok).toBe(false);
    expect(notify.error).toHaveBeenCalledWith('Could not pin conversation', {
      description: 'Retention policy forbids this',
    });
  });

  it('does not throw and falls back to the error message', async () => {
    const notify = { error: vi.fn() };
    await expect(
      runConversationAction(() => Promise.reject(new Error('Network down')), 'Could not move', notify as never)
    ).resolves.toBe(false);
    expect(notify.error.mock.calls[0][1].description).toBe('Network down');
  });

  it('returns true and stays quiet on success', async () => {
    const notify = { error: vi.fn() };
    expect(await runConversationAction(async () => 1, 'x', notify as never)).toBe(true);
    expect(notify.error).not.toHaveBeenCalled();
  });
});

describe('lifecycleActionsFor', () => {
  it('offers archive/trash for active chats', () => {
    expect(lifecycleActionsFor('Active')).toEqual(['archive', 'trash']);
    expect(lifecycleActionsFor(undefined)).toEqual(['archive', 'trash']);
  });
  it('offers restore/delete for trashed and restore/trash/delete for archived', () => {
    expect(lifecycleActionsFor('Trashed')).toEqual(['restore', 'delete']);
    expect(lifecycleActionsFor('Archived')).toEqual(['restore', 'trash', 'delete']);
  });
  it('maps actions to statuses', () => {
    expect(TARGET_STATUS).toEqual({ archive: 'Archived', trash: 'Trashed', restore: 'Active' });
  });
});

describe('Recents filters', () => {
  it('excludes every non-active status', () => {
    const f = buildChatListFilters({ channels: ['Chat'] });
    expect(f.find((x) => x[0] === 'status')?.[2]).toEqual(['Hidden', 'Archived', 'Trashed', 'Deleted']);
  });
});
