import { describe, expect, it } from 'vitest';
import { countFromStatusRows } from '@/components/knowledge/import/ingestionLabels';
import { foldCounts } from './sourceHealth';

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
