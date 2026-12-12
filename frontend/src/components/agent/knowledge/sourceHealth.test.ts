import { describe, expect, it } from 'vitest';
import { countFromStatusRows } from '@/components/knowledge/import/ingestionLabels';
import { evaluateHealth, foldCounts } from './sourceHealth';

describe('count models agree (P2-3)', () => {
  const rows = [
    { status: 'Indexed', count: 5 },
    { status: 'Error', count: 2 },
    { status: 'Skipped', count: 3 },
    { status: 'Pending', count: 1 },
    { status: 'Processing', count: 1 },
  ];

  it('foldCounts includes Skipped in the total, like the source page', () => {
    const folded = foldCounts(rows);
    expect(folded.total).toBe(12);
    expect(folded.skipped).toBe(3);
    expect(folded.total).toBe(countFromStatusRows(rows).total);
  });

  it('every bucket matches countFromStatusRows', () => {
    const folded = foldCounts(rows);
    const page = countFromStatusRows(rows);
    expect(folded.indexed).toBe(page.ready);
    expect(folded.failed).toBe(page.failed);
    expect(folded.pending).toBe(page.inProgress);
    expect(folded.skipped).toBe(page.skipped);
  });
});

describe('source Error with failed documents', () => {
  const base = { disabled: false, total: 5, ready: 3, inProgress: 0 };
  it('is needs attention when failed documents explain it, broken only when nothing does', () => {
    expect(evaluateHealth({ ...base, status: 'Error', failed: 2 })).toBe('attention');
    expect(evaluateHealth({ ...base, status: 'Error', failed: 0 })).toBe('broken');
  });
});
