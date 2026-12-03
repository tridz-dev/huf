import { describe, expect, it } from 'vitest';
import { friendlyUploadError, uploadErrorDetail, stageFiles } from './importHelpers';

describe('stageFiles', () => {
  it('rejects 0-byte files', () => {
    const [f] = stageFiles([new File([], 'a.txt')], ['txt'], []);
    expect(f.rejected).toBe('This file is empty.');
  });
  it('accepts normal files and skips duplicates', () => {
    const file = new File(['hi'], 'a.txt');
    const first = stageFiles([file], ['txt'], []);
    expect(first[0].rejected).toBeUndefined();
    expect(stageFiles([file], ['txt'], first)).toHaveLength(0);
  });
});

describe('friendlyUploadError', () => {
  it('never leaks raw exception text', () => {
    expect(friendlyUploadError(new Error('Traceback (most recent call last): boom'))).toBe(
      'This file could not be uploaded. Try again.',
    );
  });
  it('maps size and network errors', () => {
    expect(friendlyUploadError({ httpStatus: 413 })).toMatch(/too large/);
    expect(friendlyUploadError(new Error('Failed to fetch'))).toMatch(/connection/);
  });
  it('explains a damaged PDF and keeps the raw text for details', () => {
    const err = { exception: 'pypdf.errors.PdfStreamError: Stream has ended unexpectedly' };
    expect(friendlyUploadError(err)).toBe('This PDF looks damaged or is not a real PDF, so we could not read it.');
    expect(uploadErrorDetail(err)).toContain('PdfStreamError');
  });
});
