import { describe, expect, it } from 'vitest';
import { failedCountSentence, failedItemSentence } from './failedItem';
import { computeHealth, itemReason } from './ingestionLabels';

describe('failed item wording', () => {
  it('uses one sentence per kind', () => {
    expect(failedItemSentence('page')).toBe('We could not read this page.');
    expect(failedItemSentence('file')).toBe('We could not read this file.');
  });
  it('uses one count phrase', () => {
    expect(failedCountSentence(1)).toBe('This document could not be read.');
    expect(failedCountSentence(1, 'page')).toBe('This page could not be read.');
    expect(failedCountSentence(2, 'page')).toBe('2 pages could not be read.');
    expect(failedCountSentence(3)).toBe('3 documents could not be read.');
  });
  it('row reason matches the helper for urls and files', () => {
    expect(itemReason({ status: 'Error', error_message: 'KeyError', external_key: 'https://a.test/x' })).toBe(failedItemSentence('page'));
    expect(itemReason({ status: 'Error', error_message: 'KeyError' })).toBe(failedItemSentence('file'));
  });
  it('a row with a url but no key still says page', () => {
    expect(itemReason({ status: 'Error', error_message: 'KeyError', url: 'https://a.test/x' })).toBe(failedItemSentence('page'));
  });
  it('health hint matches the count helper', () => {
    const h = computeHealth(null, { total: 5, ready: 3, failed: 2, skipped: 0, inProgress: 0 }, false);
    expect(h.hint).toBe(failedCountSentence(2));
  });
});
