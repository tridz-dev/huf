import { describe, expect, it } from 'vitest';
import { itemReason } from './ingestionLabels';

describe('itemReason', () => {
  it('maps provider errors to an action', () => {
    expect(itemReason({ status: 'Error', error_message: 'Pinecone returned 401 Unauthorized' })).toBe('Invalid API key or credentials.');
  });
  it('never shows raw text', () => {
    expect(itemReason({ status: 'Error', error_message: 'KeyError: foo' })).toBe('We could not read this file.');
  });
  it('explains a damaged file and an already added file in plain words', () => {
    expect(itemReason({ status: 'Skipped', skip_reason: 'Damaged' })).toBe('This file looks damaged or is not a real document, so it was skipped.');
    expect(itemReason({ status: 'Skipped', skip_reason: 'Duplicate' })).toBe('Already added: this content is already in this source.');
  });
  it('says page, not file, for a web address', () => {
    expect(itemReason({ status: 'Error', error_message: 'KeyError: foo', external_key: 'https://site.test/a' })).toBe('We could not read this page.');
    expect(itemReason({ status: 'Skipped', external_key: 'https://site.test/a' })).toBe('This page was skipped.');
  });
});
