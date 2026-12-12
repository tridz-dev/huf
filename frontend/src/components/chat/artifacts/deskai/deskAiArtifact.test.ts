import { describe, expect, it } from 'vitest';
import { parseDeskAiArtifact, safePreviewUrl } from './deskAiArtifact';

const ORIGIN = 'https://site.test';
const target = { doctype: 'Studio Page', docname: 'claims', revision: '2026-01-01 10:00:00' };
const base = { version: 1, id: 'a1', conversation: 'c1', target };

const samples: Record<string, object> = {
  draft_diff: {
    ...base,
    kind: 'draft_diff',
    state: 'pending',
    changes: [{ label: 'Heading', before: 'Old', after: 'New' }],
  },
  record: { ...base, kind: 'record', fields: [{ label: 'Status', value: 'Open' }] },
  report_result: {
    ...base,
    kind: 'report_result',
    columns: ['name', 'status'],
    rows: [['WC-1', 'Open']],
  },
  studio_preview: { ...base, kind: 'studio_preview', url: '/dev/claims/queue' },
  error: { version: 1, id: 'e1', conversation: 'c1', kind: 'error', code: 'permission_denied', message: 'No access' },
};
const parse = (value: unknown) => parseDeskAiArtifact(JSON.stringify(value), ORIGIN);

describe('parseDeskAiArtifact', () => {
  it.each(Object.keys(samples))('accepts a valid %s', (kind) => {
    const result = parse(samples[kind]);
    expect(result.ok).toBe(true);
    if (result.ok) expect(result.artifact.kind).toBe(kind);
  });

  it.each(Object.keys(samples))('rejects an unrecognized field on %s', (kind) => {
    const result = parse({ ...samples[kind], html: '<script>alert(1)</script>' });
    expect(result.ok).toBe(false);
  });

  it('rejects unknown versions and kinds', () => {
    expect(parse({ ...samples.record, version: 2 }).ok).toBe(false);
    expect(parse({ ...samples.record, kind: 'script' }).ok).toBe(false);
  });

  it('requires revision data on a target', () => {
    const noRevision = { ...samples.record, target: { doctype: 'X', docname: 'Y' } };
    expect(parse(noRevision).ok).toBe(false);
    const noTarget: Record<string, unknown> = { ...samples.record };
    delete noTarget.target;
    expect(parse(noTarget).ok).toBe(false);
  });

  it('rejects unexpected value types and misaligned rows', () => {
    expect(parse({ ...samples.record, fields: [{ label: 'x', value: { a: 1 } }] }).ok).toBe(false);
    expect(parse({ ...samples.report_result, rows: [['only-one']] }).ok).toBe(false);
    expect(parse({ ...samples.draft_diff, state: 'applied' }).ok).toBe(false);
  });

  it('flags non-DeskAI content as not_deskai', () => {
    const result = parseDeskAiArtifact('print("hi")', ORIGIN);
    expect(result).toMatchObject({ ok: false, reason: 'not_deskai' });
    expect(parseDeskAiArtifact('{"a":1}', ORIGIN)).toMatchObject({ ok: false, reason: 'not_deskai' });
  });
});

describe('safePreviewUrl', () => {
  it('keeps same-origin Studio routes only', () => {
    expect(safePreviewUrl('/dev/app/page', ORIGIN)).toBe('/dev/app/page');
    expect(safePreviewUrl(`${ORIGIN}/studio/app/x?y=1`, ORIGIN)).toBe('/studio/app/x?y=1');
    for (const bad of [
      'https://evil.test/dev/a',
      '//evil.test/dev/a',
      '/app/user',
      'javascript:alert(1)',
      'data:text/html,<b>x</b>',
      '/dev/../app/user',
      '/dev/%2e%2e/app/user',
      '/dev/%2E%2E/app/user',
      '/dev/%252e%252e/app/user',
      '/dev/%25252e%25252e/app/user',
      '/dev/..%2fapp/user',
      '/dev/%2e%2e%2fapp',
      '/dev/a%5c..%5capp',
      '/dev/..\\app',
      '/dev/%',
      'https://user:pw@site.test/dev/a',
    ]) {
      expect(safePreviewUrl(bad, ORIGIN)).toBeNull();
    }
  });
});
