import { describe, it, expect } from 'vitest';
import { mergeConversationItemsIntoMessages } from './chatMessageList.mappers';
import type { ChatMessage } from '@/services/chatApi';

function item(over: Partial<ChatMessage>): ChatMessage {
  return { id: 'M1', conversation: 'C1', content: 'what are these?', isAgent: false, ...over };
}

describe('user bubble attachments', () => {
  it('maps persisted image attachments to thumbnails', () => {
    const out = mergeConversationItemsIntoMessages([], [
      item({
        attachments: [
          { name: 'a.png', url: '/private/files/a.png', isImage: true },
          { name: 'b.png', url: '/private/files/b.png', isImage: true },
        ],
      }),
    ]);
    expect(out[0].attachments?.map((a) => a.previewUrl)).toEqual(['/private/files/a.png', '/private/files/b.png']);
  });

  it('keeps no thumbnail for non-image files', () => {
    const out = mergeConversationItemsIntoMessages([], [
      item({ attachments: [{ name: 'r.pdf', url: '/private/files/r.pdf', isImage: false }] }),
    ]);
    expect(out[0].attachments?.[0].previewUrl).toBeUndefined();
  });
});
