import { describe, expect, it } from 'vitest';
import { itemReason } from './ingestionLabels';

describe('itemReason', () => {
  it('maps provider errors to an action', () => {
    expect(itemReason({ status: 'Error', error_message: 'Pinecone returned 401 Unauthorized' })).toBe('Invalid API key or credentials.');
  });
  it('never shows raw text', () => {
    expect(itemReason({ status: 'Error', error_message: 'KeyError: foo' })).toBe('We could not read this file.');
  });
});
