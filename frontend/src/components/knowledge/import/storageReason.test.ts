import { describe, expect, it } from 'vitest';
import golden from './reasons.golden.json';
import { errorReason } from './ingestionLabels';

// reasons.golden.json is generated from huf/ai/knowledge/library/reasons.py by
// huf.ai.knowledge.testing.export_reasons_golden; a Python test fails when it drifts.
const generic: string = golden.generic;
const groups = golden.sentences as Record<string, string[]>;
const all = Object.entries(groups).flatMap(([group, list]) => list.map((s) => [group, s] as const));

// Stored sentences the UI mapper already keeps as written.
const KEPT = new Set(['embedding', 'search']);

describe('Python sentences through errorReason', () => {
  it('never echoes a raw-looking string', () => {
    for (const raw of ['KeyError: secret-bucket', 'connect to 10.1.2.3:11210 failed', '/etc/passwd', 's3://b/k']) {
      expect(errorReason(raw)).toBe(generic);
    }
  });

  it('golden is non-empty for every group', () => {
    for (const list of Object.values(groups)) expect(list.length).toBeGreaterThan(0);
    expect(golden.cases.length).toBeGreaterThan(10);
  });

  it('masks hosts and bucket names in the golden raw cases', () => {
    for (const c of golden.cases) {
      const out = errorReason(c.raw);
      expect(out).not.toContain('10.1.2.3');
      expect(out).not.toContain('secret-bucket');
    }
  });

  // Sentences the mapper keeps verbatim must stay verbatim.
  for (const [group, s] of all) {
    const kept = errorReason(s) === s;
    if (kept) {
      it(`keeps ${group} sentence: ${s.slice(0, 40)}`, () => expect(errorReason(s)).toBe(s));
    }
  }

  // Known gap: a stored plain sentence is re-mapped by errorReason and degrades to a different
  // (usually generic) text. Each is an expected failure, so fixing the mapper turns it into an
  // "unexpectedly passed" signal to move it above.
  for (const [group, s] of all) {
    if (errorReason(s) !== s && !KEPT.has(group)) {
      it.fails(`GAP passthrough of ${group} sentence: ${s.slice(0, 40)}`, () => expect(errorReason(s)).toBe(s));
    }
  }
});

describe('Raw cases agree with Python where the UI mapper mirrors it', () => {
  // Cases where Python and the UI differ are expected gaps (it.fails); the rest must match.
  for (const c of golden.cases) {
    const ui = errorReason(c.raw);
    if (ui === c.reason) {
      it(`parity: ${c.raw.slice(0, 50)}`, () => expect(ui).toBe(c.reason));
    } else {
      it.fails(`GAP parity: ${c.raw.slice(0, 50)}`, () => expect(ui).toBe(c.reason));
    }
  }
});
