import { describe, expect, it } from 'vitest';
import {
  acceptFor,
  capabilitiesFrom,
  filesFromTransfer,
  hasFiles,
  limitToastText,
  planAdd,
  rejectionFor,
  FULL_ACCEPT,
} from './attachments';

const file = (name: string, type = '', size = 10) => new File([new Uint8Array(size)], name, { type });

describe('upload capabilities (V3-04)', () => {
  const visionOnly = capabilitiesFrom('Text,Vision', { enable_ocr: 0, stt_model: null });
  it('vision-only model: images and PDF only', () => {
    expect(acceptFor(visionOnly)).toBe('image/*,.pdf');
  });
  it('adds audio only when an STT model is set', () => {
    expect(acceptFor(capabilitiesFrom('Vision', { stt_model: 'whisper' }))).toContain('audio/*');
    expect(acceptFor(visionOnly)).not.toContain('audio');
  });
  it('OCR needs both the agent switch and the model modality', () => {
    expect(acceptFor(capabilitiesFrom('OCR', { enable_ocr: 1 }))).toContain('.txt');
    expect(acceptFor(capabilitiesFrom('OCR', { enable_ocr: 0 }))).toBe(FULL_ACCEPT);
  });
  it('unknown capabilities keep the full list and reject nothing', () => {
    expect(acceptFor(null)).toBe(FULL_ACCEPT);
    expect(rejectionFor(file('a.txt'), null)).toBeNull();
  });
  it('names the file type and the model in the rejection', () => {
    const msg = rejectionFor(file('notes.txt', 'text/plain'), visionOnly, 'gpt-4o');
    expect(msg).toContain('Text files are not supported');
    expect(msg).toContain('gpt-4o');
    expect(rejectionFor(file('a.png', 'image/png'), visionOnly)).toBeNull();
    expect(rejectionFor(file('a.pdf'), visionOnly)).toBeNull();
    expect(rejectionFor(file('a.mp3', 'audio/mpeg'), visionOnly)).toMatch(/no transcription model/);
  });
});

describe('planAdd', () => {
  const caps = capabilitiesFrom('Vision', null);
  it('accepts several images, rejects what the model cannot read', () => {
    const plan = planAdd([], [file('a.png', 'image/png'), file('b.txt'), file('c.jpg', 'image/jpeg')], { caps, maxMb: 25 });
    expect(plan.accepted.map((f) => f.name)).toEqual(['a.png', 'c.jpg']);
    expect(plan.rejected.map((r) => r.name)).toEqual(['b.txt']);
  });
  it('enforces size and the file count cap', () => {
    const big = file('big.png', 'image/png', 2 * 1024 * 1024);
    expect(planAdd([], [big], { caps, maxMb: 1 }).rejected[0].reason).toMatch(/1 MB/);
    const have = [{ name: 'x.png' }, { name: 'y.png' }];
    const plan = planAdd(have, [file('a.png', 'image/png'), file('b.png', 'image/png')], { caps, maxMb: 25, max: 3 });
    expect(plan.accepted).toHaveLength(1);
    expect(plan.rejected[0].reason).toMatch(/up to 3/);
  });
  it('keeps audio on its own', () => {
    const stt = capabilitiesFrom('Vision', { stt_model: 'w' });
    expect(planAdd([{ name: 'a.png' }], [file('v.mp3', 'audio/mpeg')], { caps: stt, maxMb: 25 }).rejected).toHaveLength(1);
    expect(planAdd([{ name: 'v.mp3', file: file('v.mp3', 'audio/mpeg') }], [file('a.png', 'image/png')], { caps: stt, maxMb: 25 }).rejected).toHaveLength(1);
  });
});

describe('paste and drop (V3-05)', () => {
  const dt = (files: File[], types = ['Files']) =>
    ({
      types,
      files,
      items: files.map((f) => ({ kind: 'file', getAsFile: () => f })),
    }) as unknown as DataTransfer;

  it('pulls files out of a transfer and names pasted screenshots', () => {
    const out = filesFromTransfer(dt([file('image.png', 'image/png')]), 123);
    expect(out[0].name).toBe('pasted-image-123.png');
    expect(filesFromTransfer(dt([file('report.pdf', 'application/pdf')]))[0].name).toBe('report.pdf');
  });
  it('ignores plain text pastes', () => {
    const text = { types: ['text/plain'], files: [], items: [{ kind: 'string', getAsFile: () => null }] } as unknown as DataTransfer;
    expect(hasFiles(text)).toBe(false);
    expect(filesFromTransfer(text)).toEqual([]);
    expect(hasFiles(dt([file('a.png')]))).toBe(true);
  });
});

describe('limitToastText (T-319)', () => {
  it('names the limit and the number of files not added', () => {
    const caps = capabilitiesFrom('Vision', null);
    const incoming = Array.from({ length: 7 }, (_, i) => file(`i${i}.png`, 'image/png'));
    const plan = planAdd([], incoming, { caps, maxMb: 25 });
    expect(plan.accepted).toHaveLength(5);
    expect(limitToastText(plan.rejected)).toEqual({
      title: 'You can attach up to 5 files.',
      description: 'Kept the first 5; 2 more files were not added.',
    });
  });
  it('is null when nothing hit the cap', () => {
    expect(limitToastText([{ reason: 'File exceeds the maximum size of 1 MB.' }])).toBeNull();
  });
});
