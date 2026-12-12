import { beforeEach, describe, expect, it, vi } from 'vitest';

const { setStatus, toastFn } = vi.hoisted(() => ({
  setStatus: vi.fn(),
  toastFn: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }),
}));
vi.mock('@/services/chat/conversationLifecycleApi', () => ({ setConversationStatus: (...a: unknown[]) => setStatus(...a) }));
vi.mock('sonner', () => ({ toast: toastFn }));

import { changeConversationStatus } from './changeStatus';

describe('changeConversationStatus', () => {
  const events: unknown[] = [];
  beforeEach(() => {
    events.length = 0;
    setStatus.mockReset();
    toastFn.mockReset();
    toastFn.error.mockReset();
    (globalThis as { window?: unknown }).window = {
      dispatchEvent: (e: { detail: unknown }) => events.push(e.detail),
    };
    (globalThis as { CustomEvent?: unknown }).CustomEvent = class {
      detail: unknown;
      constructor(_t: string, init: { detail: unknown }) {
        this.detail = init.detail;
      }
    };
  });

  it('archives, announces the new status and offers undo', async () => {
    setStatus.mockResolvedValue(undefined);
    expect(await changeConversationStatus('c1', 'archive', 'Active')).toBe(true);
    expect(setStatus).toHaveBeenCalledWith('c1', 'Archived');
    expect(events).toEqual([{ conversationId: 'c1', status: 'Archived' }]);
    expect(toastFn).toHaveBeenCalledWith('Conversation archived', expect.objectContaining({ action: expect.any(Object) }));
  });

  it('does not announce when the server rejects', async () => {
    setStatus.mockRejectedValue(new Error('nope'));
    expect(await changeConversationStatus('c1', 'trash', 'Active')).toBe(false);
    expect(events).toEqual([]);
    expect(toastFn.error).toHaveBeenCalled();
  });
});
