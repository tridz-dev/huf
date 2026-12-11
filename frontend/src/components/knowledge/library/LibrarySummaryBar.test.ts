import { describe, expect, it } from 'vitest';
import { attentionHint } from './LibrarySummaryBar';

describe('attentionHint', () => {
  it('names unreadable documents, not the connection, when only documents failed', () => {
    expect(attentionHint({ broken: 0, attention: 2 })).toMatch(/documents could not be read/);
    expect(attentionHint({ broken: 0, attention: 2 })).not.toMatch(/connection/);
  });
  it('names the connection when a source is broken', () => {
    expect(attentionHint({ broken: 1, attention: 0 })).toBe('Check the connection or credentials to bring it back.');
  });
});
