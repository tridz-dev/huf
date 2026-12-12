import { describe, it, expect, vi, beforeEach } from 'vitest';
import { forkConversation, type ForkMode } from './chatApi';

const { postMock } = vi.hoisted(() => ({ postMock: vi.fn() }));

vi.mock('@/lib/frappe-sdk', () => ({
  db: {},
  call: {
    post: postMock,
  },
}));

describe('forkConversation', () => {
  beforeEach(() => {
    postMock.mockReset();
  });

  it('calls the fork_conversation endpoint with the correct payload', async () => {
    const mode: ForkMode = 'summary';
    postMock.mockResolvedValue({
      message: {
        success: true,
        conversation_id: 'CONV-FORK-001',
        title: 'Original Chat (Fork)',
      },
    });

    const result = await forkConversation({
      conversationId: 'CONV-001',
      mode,
      title: 'Custom Fork Title',
    });

    expect(postMock).toHaveBeenCalledWith('huf.ai.agent.chat.fork_conversation', {
      conversation_id: 'CONV-001',
      mode: 'summary',
      title: 'Custom Fork Title',
    });
    expect(result.success).toBe(true);
    expect(result.conversation_id).toBe('CONV-FORK-001');
    expect(result.title).toBe('Original Chat (Fork)');
  });

  it('works without an optional title', async () => {
    postMock.mockResolvedValue({
      message: {
        success: true,
        conversation_id: 'CONV-FORK-002',
        title: 'Untitled Chat (Fork)',
      },
    });

    const result = await forkConversation({
      conversationId: 'CONV-002',
      mode: 'full_history',
    });

    expect(postMock).toHaveBeenCalledWith('huf.ai.agent.chat.fork_conversation', {
      conversation_id: 'CONV-002',
      mode: 'full_history',
      title: undefined,
    });
    expect(result.title).toBe('Untitled Chat (Fork)');
  });
});

describe('indexAttachmentsByMessage', () => {
  it('indexes the first File per message and skips unlinked rows', async () => {
    const { indexAttachmentsByMessage } = await import('./chatApi');
    const map = indexAttachmentsByMessage([
      { file_name: 'a.png', file_url: '/private/files/a.png', attached_to_name: 'M1' },
      { file_name: 'b.png', file_url: '/private/files/b.png', attached_to_name: 'M1' },
      { file_name: 'c.png', attached_to_name: 'M2' },
      { file_url: '/files/d.pdf', attached_to_name: 'M3' },
    ]);
    expect(map.get('M1')).toEqual({ name: 'a.png', url: '/private/files/a.png' });
    expect(map.has('M2')).toBe(false);
    expect(map.get('M3')?.name).toBe('d.pdf');
  });
});
