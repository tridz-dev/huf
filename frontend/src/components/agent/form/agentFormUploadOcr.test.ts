import { beforeAll, describe, expect, it, vi } from 'vitest';
import type { AgentDoc } from '@/types/agent.types';

// Pure mapping test: runs in the node environment (no jsdom needed) by stubbing the one
// window.location read that the API client does at import time.
let DEFAULT_FORM_VALUES: typeof import('./agentFormModel').DEFAULT_FORM_VALUES;
let formValuesToDoc: typeof import('./agentFormModel').formValuesToDoc;
let mapAgentDocToFormValues: typeof import('./agentFormModel').mapAgentDocToFormValues;

beforeAll(async () => {
  vi.stubGlobal('window', { location: { origin: 'http://localhost' } });
  ({ DEFAULT_FORM_VALUES, formValuesToDoc, mapAgentDocToFormValues } = await import('./agentFormModel'));
});

const doc = (over: Record<string, unknown>) => mapAgentDocToFormValues(over as Partial<AgentDoc>);

describe('file upload / OCR settings mapping', () => {
  it('defaults: uploads off, OCR off, 25 MB', () => {
    expect(DEFAULT_FORM_VALUES).toMatchObject({ allow_file_upload: false, enable_ocr: false, max_upload_size_mb: 25 });
    expect(doc({})).toMatchObject({ allow_file_upload: false, enable_ocr: false, max_upload_size_mb: 25 });
  });

  it('reads 1/0 flags from the doc', () => {
    expect(doc({ allow_file_upload: 1, enable_ocr: 1 })).toMatchObject({ allow_file_upload: true, enable_ocr: true });
    expect(doc({ allow_file_upload: 0, enable_ocr: 0 })).toMatchObject({ allow_file_upload: false, enable_ocr: false });
  });

  it.each([[0, 25], [null, 25], [undefined, 25], [10, 10], [100, 100]])('max_upload_size_mb %s loads as %s', (stored, shown) => {
    expect(doc({ max_upload_size_mb: stored }).max_upload_size_mb).toBe(shown);
  });

  it('writes the exact config keys back as 1/0', () => {
    const out = formValuesToDoc({ ...doc({}), allow_file_upload: true, enable_ocr: true, max_upload_size_mb: 12 });
    expect(out).toMatchObject({ allow_file_upload: 1, enable_ocr: 1, max_upload_size_mb: 12 });
    const off = formValuesToDoc({ ...doc({}), allow_file_upload: false, enable_ocr: false });
    expect(off).toMatchObject({ allow_file_upload: 0, enable_ocr: 0 });
  });

  it('round-trips a saved agent', () => {
    const saved = formValuesToDoc(doc({ allow_file_upload: 1, enable_ocr: 1, max_upload_size_mb: 7 }));
    expect(doc(saved)).toMatchObject({ allow_file_upload: true, enable_ocr: true, max_upload_size_mb: 7 });
  });

  it('stored values above the server hard cap are shown as stored (server clamps to 25)', () => {
    expect(doc({ max_upload_size_mb: 100 }).max_upload_size_mb).toBe(100);
  });
});
